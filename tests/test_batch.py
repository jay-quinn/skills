import sys
import io
import shlex
from http.client import IncompleteRead
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import batch_search as batch
import github_search


def repo(n, desc=""):
    return {
        "id": n,
        "full_name": f"group/tool{n}",
        "description": desc,
        "stargazers_count": n,
        "license": {"spdx_id": "MIT"},
    }


class Batch(unittest.TestCase):
    def test_paper_id_render_retains_method_when_context_matches_more_words(self):
        item = dict(
            id="2402.00001",
            title="A local vector index using Nectar",
            summary="A local vector index is expensive. We propose Nectar to share pages.",
        )
        with patch.object(batch, "fetch", return_value=(1, False, [item])):
            data = batch.search([("ids", item["id"])], budget=1)
        text = batch.render(data)
        self.assertIn("index is expensive", text)
        self.assertIn("propose Nectar", text)
        self.assertEqual(text.count("https://arxiv.org/abs/2402.00001"), 1)
        self.assertEqual(data["requests"], 1)

    def test_domain_focus_defers_homonyms_but_keeps_each_lead_and_all_ids(self):
        rows = [
            dict(
                source="paper",
                query="Dune",
                items=[
                    dict(id="a", title="Dune"),
                    dict(id="b", title="Dune of the desert"),
                    dict(
                        id="c",
                        title="A new index",
                        summary="Vector retrieval at scale.",
                    ),
                ],
            ),
            dict(
                source="arxiv",
                query="Pine tree",
                items=[
                    dict(id="d", title="Pine tree for indexing"),
                    dict(id="e", title="Pine tree survey"),
                    dict(id="f", title="Trees for vectors"),
                ],
            ),
        ]
        raw = batch.shortlist(rows)
        focused = batch.shortlist(rows, "vector retrieval")
        self.assertEqual([x["id"] for x in raw], list("adbecf"))
        self.assertEqual([x["id"] for x in focused], list("adecfb"))
        self.assertEqual(batch.shortlist(rows, ""), raw)
        self.assertEqual([x["id"] for x in rows[0]["items"]], list("abc"))

    def test_domain_focus_preserves_explicit_ids_repos_and_duplicate_evidence(self):
        rows = [
            dict(source="github", query="library", items=[repo(1), repo(2), repo(3)]),
            dict(
                source="paper",
                query="IR",
                items=[
                    dict(
                        id="b",
                        title="Requested",
                        repo="https://github.com/owner/example",
                    ),
                    dict(id="c", title="IR"),
                    dict(id="d", title="IR detectors"),
                    dict(id="e", title="Neural ranking for retrieval"),
                ],
            ),
            dict(
                source="ids",
                query="a,b",
                items=[dict(id="a", title="A"), dict(id="b", title="B")],
            ),
            dict(source="arxiv", query="failed", items=[]),
        ]
        raw = batch.shortlist(rows)
        data = batch.shortlist(rows, "retrieval ranking")
        self.assertEqual([x["id"] for x in data], ["a", "b", 1, "c", 2, "e", 3, "d"])
        self.assertEqual(data[1]["matches"], [2, 1])
        self.assertEqual(data[1]["repo"], "https://github.com/owner/example")
        self.assertEqual({x["id"] for x in raw}, {x["id"] for x in data})

    def test_focus_uses_word_boundaries_and_retains_chinese_terms(self):
        rows = [
            dict(
                source="paper",
                query="grid",
                items=[
                    dict(id="a", title="grid"),
                    dict(id="b", title="grid mapping"),
                    dict(id="c", title="跨语言检索方法"),
                    dict(id="d", title="Map processing"),
                ],
            )
        ]
        results = batch.shortlist(rows, "检索 map")
        self.assertEqual([x["id"] for x in results], list("acdb"))
        self.assertEqual(batch.shortlist([], "检索 map"), [])

    def test_domain_focus_requests_original_terms_once_with_no_extra_network(self):
        data = [
            dict(id="1", title="Robin"),
            dict(id="2", title="Robin migration"),
            dict(id="3", title="Database query plan"),
        ]
        with patch.object(batch, "fetch", return_value=(None, True, data)) as net:
            r = batch.search(
                [("paper", "Robin")], budget=1, limit=2, focus="database query"
            )
        net.assert_called_once_with("paper", "Robin", 10)
        self.assertEqual([x["id"] for x in r["results"]], ["1", "3"])
        self.assertEqual(r["unique"], 3)
        self.assertEqual(len(r["queries"][0]["items"]), 3)
        self.assertEqual(r["requests"], 1)

    def test_abstract_verification_keeps_method_beside_problem(self):
        text = (
            b'<blockquote class="abstract mathjax">'
            b"Existing workloads need a huge vector index. "
            b"We propose Nectar, a page sharing policy. "
            b"This additional text is not part of the method.</blockquote>"
        )
        with patch.object(batch, "urlopen", return_value=io.BytesIO(text)) as net:
            item = dict(kind="paper", id="2402.00001")
            result = batch.verify(item, "vector index Nectar", 3)
        self.assertIn("huge vector index", result["excerpt"])
        self.assertIn("We propose Nectar", result["excerpt"])
        self.assertNotIn("additional text", result["excerpt"])
        self.assertLessEqual(len(result["excerpt"]), 440)
        self.assertEqual(net.call_count, 1)

    def test_directory_tie_favors_two_corroborating_words(self):
        lines = [
            f"- [local](https://github.com/org/candidate-{i}) - Local document search."
            for i in range(10)
        ]
        lines += [
            "- [tool](https://github.com/tools/document-search) - Local document search.",
            "- [label](https://github.com/tools/local-search) - Cloud hosting.",
        ]
        got = batch.directory_leads(
            "\n".join(lines), "org/list", "local document search"
        )
        self.assertEqual(got[0]["name"], "tools/document-search")
        self.assertEqual(
            [x["name"] for x in got[1:]], [f"org/candidate-{i}" for i in range(7)]
        )

    def test_collection_recovers_late_repositories_when_search_is_limited(self):
        data = (
            b"# Curated list of indexing tools\n"
            + b"intro\n" * 43000
            + b"- [Finder](https://github.com/demo/finder) [![CI](https://badge.example/ci)](https://ci.example/) - Search local documents.\n"
            + b"- [Other](https://github.com/demo/other) - Translates documents.\n"
            + b"- [Mirror](https://github.com/DEMO/FINDER/tree/main) - Search local documents.\n"
            + b"- [Indexer](https://github.com/example/indexer.git) - Local document search.\n"
        )
        with (
            patch.object(batch, "fetch", side_effect=HTTPError("", 403, "", {}, None)),
            patch.object(batch, "urlopen", return_value=io.BytesIO(data)) as net,
        ):
            r = batch.search(
                [("github", "local search")],
                readmes=["group/awesome-indexes"],
                focus="search local document",
                budget=2,
            )
        self.assertEqual((r["requests"], r["received"], net.call_count), (2, 0, 1))
        self.assertTrue(r["partial"])
        self.assertEqual(r["queries"][0]["error"], "HTTP 403")
        check = r["checks"][0]
        self.assertFalse(check["truncated"])
        self.assertEqual(
            [x["name"] for x in check["related_repos"]],
            ["demo/finder", "example/indexer"],
        )
        self.assertIn("Search local documents", check["related_repos"][0]["excerpt"])
        shown = batch.render(r)
        self.assertIn("directory leads (unverified)", shown)
        self.assertIn("https://github.com/demo/finder", shown)
        self.assertIn("https://github.com/example/indexer", shown)
        self.assertNotIn("badge.example", shown)
        self.assertNotIn("demo/other", shown)
        self.assertNotIn("DEMO/FINDER", shown)

    def test_collection_bounds_and_untrusted_markdown(self):
        bad = (
            "# Awesome local search tools\n"
            "- [source](https://github.com/team/list) - Local search.\n"
            "- [topic](https://github.com/topics/local) - Local search.\n"
            "- [path](https://example.test/https://github.com/owner/decoy) - Local search.\n"
            "- [fake](https://github.com.example.com/owner/fake) - Local search.\n"
            "- [bad](https://github.com/owner/bad%20link) - Local search.\n"
            "- [relative](https://github.com/../oops) - Local search.\n"
            "- [ambiguous](https://github.com/g/a) or [alternative](https://github.com/g/b) - Local search.\n"
            "- [license](https://github.com/team/list/blob/main/LICENSE) - MIT License.\n"
            "- [badge](https://github.com/group/badge/actions/workflows/build.yml) - Local search.\n"
            "- [url](https://github.com/group/url) - https://example.com/local/search\n"
            "- ![search](https://github.com/group/picture) - Local search.\n"
        )
        useful = "".join(
            f"- [tool {n}](https://github.com/Tools/X-{n}) - Supports local search.\n"
            for n in range(12)
        )
        body = (bad + useful).encode() + b".\n" * (1024 * 1024)
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body)):
            r = batch.search([], readmes=["team/list"], focus="local search", budget=1)
        check = r["checks"][0]
        self.assertEqual(
            [x["name"] for x in check["related_repos"]],
            ["Tools/X-" + str(n) for n in range(8)],
        )
        self.assertTrue(check["truncated"])
        self.assertTrue(r["partial"])
        self.assertNotIn("license_note", check)
        self.assertIn("truncated", batch.render(r))
        self.assertNotIn("example.com", batch.render(r))

    def test_collection_does_not_invent_matches_or_expand_normal_readmes(self):
        line = "- [tool](https://github.com/demo/one) - Supports local search.\n"
        for query in ("", "视频 解码"):
            with patch.object(batch, "urlopen", return_value=io.BytesIO(line.encode())):
                r = batch.search(
                    [], readmes=["team/awesome-tools"], focus=query, budget=1
                )
                self.assertEqual(r["checks"][0]["related_repos"], [])
                self.assertNotIn("https://github.com/demo/one", batch.render(r))
        data = b"Normal project README.\n" + b"x " * 128000 + line.encode()
        with patch.object(batch, "urlopen", return_value=io.BytesIO(data)):
            result = batch.search(
                [], readmes=["team/tool"], focus="local search", budget=1
            )
        check = result["checks"][0]
        self.assertTrue(check["truncated"])
        self.assertNotIn("related_repos", check)
        self.assertNotIn("demo/one", batch.render(result))

    def test_collection_chinese_and_markdown_tables(self):
        line = "| [文档工具](https://github.com/org/table) | 支持离线提取表格，无需联网。 |\n"
        with patch.object(batch, "urlopen", return_value=io.BytesIO(line.encode())):
            r = batch.search(
                [], readmes=["org/awesome-docs"], focus="离线 表格", budget=1
            )
        self.assertEqual(r["checks"][0]["related_repos"][0]["name"], "org/table")
        self.assertIn("支持离线提取表格", batch.render(r))

    def test_search_limit_keeps_direct_readmes_in_the_same_batch(self):
        bodies = [
            io.BytesIO(b"Search the literature locally."),
            io.BytesIO(b"Search the archives by date."),
        ]
        with (
            patch.object(
                batch, "fetch", side_effect=HTTPError("", 403, "", {}, None)
            ) as fetch,
            patch.object(batch, "urlopen", side_effect=bodies) as net,
        ):
            data = batch.search(
                [("github", "archive search")],
                readmes=["team/one", "group/two"],
                budget=3,
                focus="search",
            )
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(net.call_count, 2)
        self.assertEqual((data["requests"], data["received"]), (3, 0))
        self.assertTrue(data["partial"])
        self.assertEqual(data["queries"][0]["error"], "HTTP 403")
        output = batch.render(data)
        self.assertIn("Search the literature locally.", output)
        self.assertIn("Search the archives by date.", output)
        self.assertIn("https://github.com/team/one", output)
        self.assertIn("https://github.com/group/two", output)

    def test_readme_paper_links_are_unverified_deduplicated_and_bounded(self):
        text = (
            "The project supports evaluation. See our [paper](https://arxiv.org/pdf/2401.00001v2.pdf).\n"
            "A new version is at https://arxiv.org/abs/2401.00001v3.\n"
            "Earlier work arXiv: 2302.1000. Also https://www.arxiv.org/html/2403.00003v1.\n"
            "Extra reference https://arxiv.org/abs/2403.00004."
        )
        with patch.object(
            batch, "urlopen", return_value=io.BytesIO(text.encode())
        ) as net:
            data = batch.search([], readmes=["org/tool"], budget=1, focus="supports")
        self.assertEqual((net.call_count, data["requests"]), (1, 1))
        refs = data["checks"][0]["linked_papers"]
        self.assertEqual(refs, ["2401.00001", "2302.1000", "2403.00003"])
        output = batch.render(data)
        note = next(line for line in output.splitlines() if "README links" in line)
        self.assertIn("verify attribution", note)
        self.assertEqual(note.count("https://arxiv.org/abs/"), 3)
        for ref in refs:
            self.assertIn("https://arxiv.org/abs/" + ref, note)
        self.assertNotIn("2403.00004", note)

    def test_do_not_turn_similar_domains_or_malformed_ids_into_paper_links(self):
        text = (
            b"This project supports document indexing.\n"
            b"https://notarxiv.org/abs/2401.00001 https://arxiv.org.invalid/abs/2401.00002\n"
            b"https://arxiv.org/abs/2401.123456 arXiv:2401.00003more\n"
            b"https://example.com/arxiv.org/abs/2401.00004 arxiv:2401.00005v0"
        )
        with patch.object(batch, "urlopen", return_value=io.BytesIO(text)):
            data = batch.search([], readmes=["team/tool"], budget=1)
        self.assertEqual(data["checks"][0]["linked_papers"], [])
        self.assertNotIn("README links", batch.render(data))

    def test_discovered_repositories_are_citable_without_an_extra_request(self):
        with patch.object(batch, "fetch", return_value=(1, False, [repo(7)])):
            data = batch.search([("github", "search tool")], budget=1)
        self.assertEqual(data["requests"], 1)
        self.assertIn("https://github.com/group/tool7", batch.render(data))

    def test_three_method_queries_preserve_originals_without_atom_feed(self):
        # One original and a shared secondary source for each research direction.
        methods = ("First method", "Second method", "Third method")

        def lookup(query, timeout, *, details):
            index = methods.index(query) + 1
            return [
                dict(id=f"2401.0000{index}", title=query, summary="Original work"),
                dict(id="2401.00004", title="Overview", summary="Background"),
            ]

        with (
            patch.object(batch.paper_index, "search", side_effect=lookup),
            patch.object(batch.arxiv_search, "by_ids") as atom,
            patch.object(batch.time, "sleep"),
        ):
            result = batch.search(
                [("paper", name) for name in methods], limit=3, budget=3
            )
        self.assertEqual([row["title"] for row in result["results"]], list(methods))
        self.assertEqual(result["unique"], 4)
        self.assertEqual(result["requests"], 3)
        self.assertTrue(result["partial"])
        atom.assert_not_called()

    def test_title_and_normalized_permalink_stay_together(self):
        hits = [
            dict(id="2401.00001", title="First work", summary="First summary."),
            dict(id="2401.00002", title="Second work", summary="Second summary."),
        ]
        with patch.object(batch, "fetch", return_value=(2, False, hits)):
            r = batch.search([("ids", "2401.00001v2,2401.00002")], budget=1)
        lines = batch.render(r).splitlines()
        for item in hits:
            url = "https://arxiv.org/abs/" + item["id"]
            matching = [line for line in lines if url in line]
            self.assertEqual(len(matching), 1)
            self.assertIn(item["title"], matching[0])
        self.assertEqual(r["requests"], 1)

    def test_short_license_declaration_survives_readme_cleanup(self):
        for declaration, expected in (
            ("## License\n\nMIT", "MIT"),
            ("## 📝 License\n**MIT**", "MIT"),
            ("### 许可证\n[BSD-3-Clause](LICENSE)", "BSD-3-Clause"),
            ("## 라이선스\n이 프로젝트는 MIT 라이선스를 따릅니다.", "MIT 라이선스"),
        ):
            with self.subTest(declaration=declaration):
                body = "# Index\nSearch local documents.\n" + declaration
                with patch.object(
                    batch, "urlopen", return_value=io.BytesIO(body.encode())
                ) as net:
                    r = batch.search([], readmes=["group/tool"], budget=1)
                self.assertEqual(net.call_count, 1)
                self.assertEqual(r["requests"], 1)
                self.assertIn(expected, r["checks"][0].get("license_note", ""))
                self.assertIn("README license (check scope)", batch.render(r))

    def test_short_license_needs_its_own_section_and_direct_statement(self):
        for body in (
            "People at MIT\nMIT",
            "## Third party license\nMIT",
            "## License\n\n## Credits\nMIT",
            "## License\nExample only\nMIT",
            "## License\nMIT for demonstration data",
            "## License\n    MIT",
            "~~~markdown\n## License\nMIT\n~~~",
            "~~~markdown\n## License\nApache-2.0\n~~~",
            "## License\n~~~\nMIT\n~~~",
            "## License\n\x60\x60\x60MIT\n\x60\x60\x60",
            "## License\n\x60\x60\x60\nMIT\n\x60\x60\x60",
            "## License\n\tMIT",
            "## License\nTODO",
        ):
            with self.subTest(body=body):
                self.assertFalse(batch.license_note(body))

    def test_short_license_does_not_displace_restrictions(self):
        body = (
            "## License\nMIT\nModels for research only.\n"
            "Training data for non-commercial use only."
        )
        note = batch.license_note(body)
        self.assertIn("Models for research only", note)
        self.assertIn("Training data for non-commercial use only", note)
        self.assertLessEqual(len(note), 385)

    def test_existing_readme_keeps_license_scope_without_another_request(self):
        body = (
            "The library supports fast document conversion.\n"
            "Read the documentation for usage examples.\n"
            * 8
            + "Source code is under the MIT license.\n"
            + "Weights are licensed for non-commercial research only."
        )
        with patch.object(
            batch, "urlopen", return_value=io.BytesIO(body.encode())
        ) as net:
            data = batch.search([], readmes=["org/tool"], focus="conversion", budget=1)
        self.assertEqual(net.call_count, 1)
        self.assertEqual(data["requests"], 1)
        rendered = batch.render(data)
        self.assertIn("document conversion", rendered)
        self.assertIn("MIT license", rendered)
        self.assertIn("non-commercial research only", rendered)
        self.assertLessEqual(len(data["checks"][0]["license_note"]), 385)

    def test_readme_restriction_overrides_early_boilerplate_in_excerpt(self):
        body = (
            "License\nLicensed under the Apache License, Version 2.0.\n"
            "Tools use MIT-licensed examples.\n"
            "本项目附带的识别模型仅限非商业用途。\n"
            "Use the supplied tool to extract text."
        )
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body.encode())):
            r = batch.search([], readmes=["team/project"], focus="extract", budget=1)
        self.assertIn("仅限非商业用途", batch.render(r))
        self.assertNotIn("License / ", r["checks"][0]["license_note"])

    def test_no_license_from_name_badge_or_absent_text(self):
        body = b"![MIT License](https://example.test/)\nTools for license plate recognition."
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body)):
            data = batch.search(
                [], readmes=["mit/vision"], focus="recognition", budget=1
            )
        self.assertFalse(data["checks"][0].get("license_note"))
        self.assertNotIn("README license", batch.render(data))

    def test_unknown_license_is_not_open_source_evidence(self):
        item = repo(1)
        item["license"] = {"spdx_id": "NOASSERTION"}
        with patch.object(batch, "fetch", return_value=(1, False, [item])):
            output = batch.render(batch.search([("github", "library")], budget=1))
        self.assertIn("NOASSERTION", output)
        self.assertNotIn("MIT", output)

    def test_default_mixed_query_shows_repositories_after_long_id_list(self):
        ids = [f"2401.{n:05d}" for n in range(1, 13)]

        def network(source, query, timeout):
            if source == "ids":
                return 12, False, [dict(id=k, title="Paper " + k) for k in ids]
            return 15, False, [repo(n) for n in range(1, 16)]

        jobs = [("github", "library"), ("ids", ",".join(ids))]
        with patch.object(batch, "fetch", side_effect=network) as fetch:
            result = batch.search(jobs, budget=2)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual([x["id"] for x in result["results"][:12]], ids)
            shown = [x for x in result["results"] if x["kind"] == "repo"]
            self.assertEqual(len(shown), 8)
            self.assertIn("group/tool4", batch.render(result))
            limited = batch.search(jobs, limit=12, budget=2)
            self.assertEqual(len(limited["results"]), 12)
            self.assertEqual(limited["unique"], 27)
            self.assertEqual(limited["requests"], 2)

    def test_paper_keeps_abstract_repository_citation_outside_excerpt(self):
        body = (
            "We present a new library for large-scale retrieval. " * 20
            + "Code is at https://github.com/PublicOrg/Library. "
            + "Also see https://github.com/publicorg/library/tree/main/example, "
            + "and https://github.com/Third/Other.git."
        )
        item = dict(id="2401.00001", title="Retrieval library", summary=body)
        with patch.object(batch, "fetch", return_value=(1, False, [item])) as fetch:
            result = batch.search([("ids", item["id"])], budget=1)
        self.assertEqual(fetch.call_count, 1)
        output = batch.render(result)
        self.assertIn("abstract links", output)
        self.assertIn("https://github.com/PublicOrg/Library", output)
        self.assertIn("https://github.com/Third/Other", output)
        self.assertNotIn("library/tree", output)
        self.assertEqual(output.lower().count("github.com/publicorg/library"), 1)
        self.assertIn("We present", output)

    def test_abstract_citation_ignores_invalid_urls_and_non_repositories(self):
        bad = (
            "https://github.com.example.com/a/b https://github.com/../oops "
            "https://github.com/search/results https://github.com/topics/vision "
            "https://notgithub.com/a/b https://github.com/one"
        )
        self.assertEqual(batch.abstract_repos(bad), [])
        self.assertEqual(batch.abstract_repos(""), [])
        links = " ".join(f"https://github.com/org/p-{n}" for n in range(10))
        self.assertEqual(len(batch.abstract_repos(links)), 3)

    def test_id_lookup_uses_method_not_incidental_claim_for_excerpt(self):
        body = (
            "We evaluate a common metric in a separate study. "
            "We present a fast caching algorithm for data processing. "
            "We evaluate the baseline in a separate study."
        )
        item = dict(id="2401.00001", title="Fast caching algorithm", summary=body)
        with patch.object(batch, "fetch", return_value=(1, False, [item])):
            result = batch.search([("ids", item["id"])], budget=1)
        self.assertIn("We present a fast caching algorithm", batch.render(result))

    def test_rank_by_requested_feature_without_changing_the_network_query(self):
        leaders = [repo(i, "document library") for i in range(1, 5)]
        unrelated = repo(
            999999, "unrelated example https://domain.example/document/library"
        )
        tail = [repo(i, "document library viewer") for i in range(5, 22)]
        feature = repo(25, "document library for extracting and searching tables")
        items = leaders + [unrelated] + tail + [feature]
        with patch.object(
            batch, "fetch", return_value=(len(items), False, items)
        ) as net:
            data = batch.search(
                [("github", "document library")],
                budget=1,
                limit=6,
                focus="search table",
            )
        self.assertEqual(net.call_count, 1)
        self.assertEqual(net.call_args.args[1], "document library")
        ids = [x["id"] for x in data["results"]]
        self.assertEqual(ids[:4], [1, 2, 3, 4])
        self.assertIn(25, ids)
        self.assertNotIn(999999, ids)
        self.assertEqual(data["unique"], len(items))

    def test_readme_search_keeps_high_ranked_hits_with_sparse_descriptions(self):
        items = [repo(i) for i in range(1, 7)] + [
            repo(i, "document library search") for i in range(20, 35)
        ]
        with patch.object(batch, "fetch", return_value=(len(items), False, items)):
            data = batch.search(
                [("github", "document library in:readme")],
                budget=1,
                limit=8,
                focus="search",
            )
        self.assertEqual([x["id"] for x in data["results"][:6]], list(range(1, 7)))
        self.assertEqual(len(data["results"]), 8)

    def test_requested_ids_do_not_disappear_behind_discovery(self):
        ids = [f"2401.{n:05d}" for n in range(1, 10)]

        def fetch(source, query, timeout):
            if source == "ids":
                return (
                    len(ids),
                    False,
                    [
                        dict(id=x, title="Target " + x, summary="Original abstract")
                        for x in ids
                    ],
                )
            return (
                None,
                True,
                [
                    dict(
                        id=x, title="Index " + x, repo="https://github.com/example/repo"
                    )
                    for x in [ids[0]] + [f"2311.{n:05d}" for n in range(12)]
                ],
            )

        with (
            patch.object(batch, "fetch", side_effect=fetch),
            patch.object(batch.time, "sleep"),
        ):
            jobs = [("paper", "one"), ("paper", "two"), ("ids", ",".join(ids))]
            r = batch.search(jobs, budget=3)
            tiny = batch.search(jobs, budget=3, limit=3)
        self.assertEqual([x["id"] for x in r["results"][:9]], ids)
        self.assertEqual(r["results"][0]["title"], "Target " + ids[0])
        self.assertEqual(r["results"][0]["repo"], "https://github.com/example/repo")
        self.assertEqual(len(r["results"]), 12)
        self.assertEqual(len(tiny["results"]), 3)
        self.assertIn("verified_not_shown=" + ",".join(ids[3:]), batch.render(tiny))
        self.assertNotIn("missing=", batch.render(tiny))

    def test_no_query_term_alias_or_silent_clipping(self):
        data = [dict(id="2301.00001", title="Test")]
        with patch.object(batch.arxiv_search, "by_ids", return_value=(1, False, data)):
            r = batch.search([("ids", "2301.00001,2302.00002")], budget=1)
        self.assertIn("missing=2302.00002", batch.render(r))
        self.assertNotIn("verified_not_shown", batch.render(r))

    def test_arxiv_id_batch_one_request_missing_and_stray(self):
        ids = "2301.00001,2302.00002,2301.00001"
        with patch.object(
            batch.arxiv_search,
            "by_ids",
            return_value=(
                2,
                False,
                [
                    dict(id="2301.00001", title="First"),
                    dict(id="2303.00003", title="Unrequested"),
                ],
            ),
        ) as fetch:
            r = batch.search([("ids", ids)], budget=1)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(r["requests"], 1)
        self.assertTrue(r["partial"])
        self.assertEqual(r["queries"][0]["missing_ids"], ["2302.00002"])
        self.assertEqual([x["title"] for x in r["results"]], ["First"])
        self.assertIn("missing=2302.00002", batch.render(r))

    def test_arxiv_id_preflight_and_rate_limit(self):
        with patch.object(batch, "fetch") as fetch:
            for ids in (
                "123",
                "2301.00001,",
                "2301.00001?evil",
                "https://example.com",
                ",".join(f"2301.{n:05d}" for n in range(13)),
            ):
                with self.assertRaises(ValueError):
                    batch.search([("ids", ids)], budget=1)
            fetch.assert_not_called()
        with patch.object(
            batch, "fetch", side_effect=HTTPError("", 429, "", {}, None)
        ) as fetch:
            r = batch.search([("ids", "2301.00001"), ("arxiv", "ti:papers")], budget=2)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(r["queries"][1]["error"], "skipped_after_limit")
        self.assertTrue(r["partial"])

    def test_arxiv_id_success_preserves_order(self):
        papers = [
            dict(id="2302.00002", title="Two"),
            dict(id="2301.00001", title="One"),
        ]
        with patch.object(
            batch.arxiv_search, "by_ids", return_value=(2, False, papers)
        ) as fetch:
            r = batch.search([("ids", "2301.00001v2,2302.00002,2301.00001")], budget=1)
        self.assertEqual(fetch.call_args.args[0], ["2301.00001", "2302.00002"])
        self.assertEqual([x["title"] for x in r["results"]], ["One", "Two"])
        self.assertFalse(r["partial"])

    def test_feature_evidence_prefers_a_short_feature_line(self):
        body = (
            "- A long comparison with other systems: "
            + ("extensive " * 34)
            + "table extraction with a competitor.\n- Formats tables and equations for long reports."
        )
        self.assertIn("Formats tables", batch.excerpt(body, "table"))

    def test_feature_evidence_covers_multiple_terms(self):
        body = b"""- OCR support for scanned PDFs and local images with extraction
- Formats tables and equations, inline math and references
- Exports to Markdown or HTML
"""
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body)):
            proof = batch.verify(
                dict(repo(7), kind="repo"), "table extraction markdown OCR local", 2
            )
        self.assertIn("tables", proof["excerpt"])
        self.assertIn("Markdown", proof["excerpt"])
        self.assertIn("OCR", proof["excerpt"])
        self.assertLessEqual(len(proof["excerpt"]), 480)

    def test_feature_in_unsegmented_text_and_mixed_language_readme(self):
        body = (
            "English | 中文\n"
            "切换语言请打开设置页面，选择语言/Language。\n"
            "- 支持离线运行，无需连接网络。\n"
            "安装前请在本地下载模型文件。\n"
            "运行时可选CPU模式。"
        )
        proof = batch.excerpt(body, "offline 离线 CPU model 模型", 90, passages=3)
        for expected in ("离线运行", "下载模型文件", "CPU模式"):
            self.assertIn(expected, proof)
        self.assertNotIn("语言/Language", proof)

    def test_feature_near_end_of_long_chinese_line(self):
        body = "用户界面介绍\n" + "界面说明" * 70 + "支持表格导出为本地文件。"
        snippet = batch.excerpt(body, "表格", 64, passages=3)
        self.assertIn("表格导出", snippet)
        self.assertLessEqual(len(snippet), 66)

    def test_english_words_do_not_match_substrings(self):
        body = "- A stable build supports extra input formats.\nA table viewer."
        self.assertEqual(batch.excerpt(body, "table"), "A table viewer.")

    def test_badges_and_language_switches_are_not_feature_evidence(self):
        body = (
            "![Downloads](https://example.test/)\nEnglish | 简体中文 | Deutsch\n"
            "完整发行包支持离线运行，无需连接网络。\n"
            "$ pip install example[cpu]\n"
            "Use the supplied weights to run locally."
        )
        proof = batch.excerpt(body, "离线 中文 download weights CPU", 85, passages=3)
        self.assertIn("离线运行", proof)
        self.assertIn("[cpu]", proof)
        self.assertIn("supplied weights", proof)
        self.assertNotIn("English", proof)
        self.assertNotIn("Downloads", proof)

    def test_no_badge_only_proof(self):
        with patch.object(
            batch,
            "urlopen",
            return_value=io.BytesIO(b"![Build](https://example.test/)"),
        ):
            with self.assertRaisesRegex(ValueError, "empty excerpt"):
                batch.verify(dict(repo(7), kind="repo"), "build", 3)

    def test_feature_evidence_next_to_badge(self):
        body = b"![logo](https://example.test/) Supports offline conversion."
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body)):
            proof = batch.verify(dict(repo(7), kind="repo"), "offline", 3)
        self.assertEqual(proof["excerpt"], "Supports offline conversion.")

    def test_broaden_only_plain_repository_topics(self):
        unchanged = [
            '"office data server"',
            "office data server language:go",
            "device server",
            "storage server linux",
            "office -data server",
        ]
        for q in unchanged:
            self.assertEqual(batch.topic(q), q)
        with patch.object(batch, "fetch", return_value=(0, False, [])) as net:
            result = batch.search(
                [("github", "office data servers"), ("github", "office data")], budget=1
            )
        self.assertEqual(net.call_count, 1)
        self.assertEqual(net.call_args.args[1], "office data")
        self.assertIn("office data", batch.render(result))

    def test_focus_selects_detailed_feature_over_off_topic_table(self):
        body = "| convert | Convert a document to text |\nThe pipeline supports table extraction from scans with bounding boxes."
        self.assertIn(
            "table extraction", batch.excerpt(body, "document table extraction")
        )

    def test_direct_evidence_budget_and_failure(self):
        with patch.object(batch, "urlopen") as net:
            for names in (["a/b", "a/c"], ["foo/bar/other"], ["../bad"]):
                with self.assertRaises(ValueError):
                    batch.search([], readmes=names, budget=1)
            net.assert_not_called()
        with patch.object(
            batch,
            "urlopen",
            side_effect=[
                io.BytesIO(
                    b"Read any document locally.\nTable extraction works on scanned pages."
                ),
                HTTPError("", 404, "missing", {}, None),
            ],
        ) as net:
            r = batch.search(
                [], readmes=["org/A", "org/a", "org/B"], focus="table", budget=2
            )
        self.assertEqual(net.call_count, 2)
        self.assertEqual(r["requests"], 2)
        self.assertIn("Table extraction", batch.render(r))
        self.assertIn("org/B", batch.render(r))
        self.assertEqual(r["checks"][1]["error"], "HTTP 404")
        self.assertTrue(r["partial"])

    def test_repo_well_supported_beyond_first_ten(self):
        items = [repo(n) for n in range(1, 40)]
        items[17].update(stargazers_count=10000, description="Data extraction")
        ranked = batch.ordered(dict(query="data", source="github", items=items))
        self.assertIn(18, [x["id"] for x in ranked[:8]])

    def test_evidence_includes_named_operation_and_repository(self):
        project = dict(repo(5), kind="repo")
        body = b"""# Project
Data MCP is a powerful project for the modern data community.
| tool | purpose |
| \x60lookup_entries\x60 | Search data by date or topic | paged |
Read the paper at https://arxiv.org/abs/2402.12345v1
"""
        with patch.object(batch, "urlopen", return_value=io.BytesIO(body)):
            proof = batch.verify(project, "data mcp", 2)
        self.assertIn("lookup_entries", proof["excerpt"])
        self.assertEqual(proof["linked_papers"], ["2402.12345"])
        self.assertIn("group/tool5", proof["url"])
        with self.assertRaises(ValueError):
            batch.verify(dict(project, full_name="../escape"), "data mcp", 2)

    def test_broken_body_keeps_other_source(self):
        def fetch(source, q, timeout):
            if source == "github":
                raise IncompleteRead(b"sensitive")
            return None, True, [dict(id="2401.12345", title="search example")]

        with patch.object(batch, "fetch", side_effect=fetch):
            r = batch.search([("github", "tool"), ("paper", "search")], budget=2)
        self.assertEqual(r["queries"][0]["error"], "IncompleteRead")
        self.assertIsNone(r["queries"][1]["has_more"])
        self.assertEqual(r["results"][0]["id"], "2401.12345")
        self.assertIn("1/?", batch.render(r))
        self.assertNotIn("sensitive", str(r))

    def test_paper_abstract_and_unknown_index(self):
        page = b'<blockquote class="abstract mathjax"><p>Here &amp; there.</p></blockquote>'
        paper = dict(id="2402.12345", title="Example", kind="paper")
        with patch.object(batch, "urlopen", return_value=io.BytesIO(page)):
            result = batch.verify(paper, "example", 2)
        self.assertEqual(result["excerpt"], "Here & there.")
        with patch.object(batch, "urlopen", return_value=io.BytesIO(b"error")):
            with self.assertRaises(ValueError):
                batch.verify(paper, "example", 2)

    def test_keep_api_top_four_and_topic_overview(self):
        items = [repo(i) for i in range(1, 5)] + [
            repo(20 + i, "data tool") for i in range(9)
        ]
        order = batch.ordered(dict(query="data tool", source="github", items=items))
        self.assertEqual([item["id"] for item in order[:4]], [1, 2, 3, 4])
        papers = [
            dict(id=str(i), title="data tool", summary="data tool") for i in range(8)
        ]
        papers.append(dict(id="last", title="data tool survey"))
        top = batch.ordered(dict(query="data tool", source="paper", items=papers))[:3]
        self.assertIn("last", [p["id"] for p in top])
        self.assertEqual(top[0]["id"], "0")

    def test_existing_output_refused_before_search(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.json"
            path.write_text("keep", encoding="utf8")
            with (
                patch.object(batch, "fetch") as fetch,
                patch.object(sys, "stderr", io.StringIO()),
                patch.object(
                    sys, "argv", ["batch", "--repo", "query", "--output", str(path)]
                ),
            ):
                with self.assertRaises(SystemExit) as error:
                    batch.main()
            self.assertEqual(error.exception.code, 2)
            fetch.assert_not_called()
            self.assertEqual(path.read_text(encoding="utf8"), "keep")

    def test_diversity_dedup_and_cap(self):
        pages = [
            (3, False, [repo(1, "alpha"), repo(2), repo(3)]),
            (2, False, [repo(1, "beta"), repo(4, "beta")]),
        ]
        with (
            patch.object(batch, "fetch", side_effect=pages) as fetch,
            patch.object(batch.time, "sleep"),
        ):
            r = batch.search(
                [("github", "alpha"), ("github", "beta"), ("github", "beta")],
                budget=2,
                limit=2,
            )
        self.assertEqual((fetch.call_count, r["unique"], r["received"]), (2, 4, 5))
        self.assertEqual({x["id"] for x in r["results"]}, {1, 4})
        self.assertEqual(len(r["queries"][0]["items"]), 3)
        self.assertIn("group/tool4", batch.render(r))
        self.assertFalse(r["partial"])

    def test_failure_is_not_empty(self):
        def get(source, query, timeout):
            if source == "github":
                raise HTTPError("", 429, "no secret", {}, None)
            return None, False, [{"id": "2301.12345", "title": "A", "summary": "text"}]

        with patch.object(batch, "fetch", side_effect=get):
            r = batch.search(
                [("github", "a"), ("github", "b"), ("paper", "c")], budget=3
            )
        self.assertEqual((r["requests"], r["unique"]), (2, 1))
        self.assertTrue(r["partial"])
        self.assertIsNone(r["queries"][0]["total"])
        self.assertEqual(r["queries"][1]["error"], "skipped_after_limit")
        self.assertNotIn("secret", str(r))

    def test_zero_results_and_malformed_page(self):
        with patch.object(batch, "fetch", return_value=(0, False, [])):
            self.assertFalse(
                batch.search([("github", "no match")], budget=1)["partial"]
            )
        with patch.object(batch, "fetch", return_value=(2, True, [repo(1)])):
            self.assertTrue(batch.search([("github", "small")], budget=1)["partial"])

    def test_no_silent_budget_overrun(self):
        with patch.object(batch, "fetch") as fetch:
            with self.assertRaises(ValueError):
                batch.search([("github", "a"), ("paper", "b")], budget=1)
            with self.assertRaises(ValueError):
                batch.search([("github", "a")], budget=1, check=1)
            with self.assertRaises(ValueError):
                batch.search(
                    [("github", "a")],
                    budget=2,
                    readmes=["owner/repo-a", "owner/repo-b"],
                )
            fetch.assert_not_called()

    def test_documented_search_budget_covers_queries_and_readme(self):
        def fake_fetch(source, query, timeout):
            if source == "github":
                return 1, False, [repo(1, "Sample tool")]
            return (
                1,
                False,
                [dict(id="2401.12345", title="Sample paper", summary="Evaluation")],
            )

        def fake_verify(item, query, timeout):
            return dict(url="https://example.invalid/", excerpt="public evidence")

        with (
            patch.object(batch, "fetch", side_effect=fake_fetch) as fetch,
            patch.object(batch, "verify", side_effect=fake_verify) as verify,
            patch.object(batch.time, "sleep"),
        ):
            result = batch.search(
                [("github", "sample tool"), ("paper", "method evaluation")],
                budget=3,
                readmes=["owner/project"],
            )
        self.assertEqual(result["requests"], 3)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(verify.call_count, 1)

    def test_broad_first_round_examples_run_with_two_requests_in_reserve(self):
        guide = Path(__file__).resolve().parents[1] / "references/multi-agent.md"
        lines = guide.read_text(encoding="utf8").splitlines()
        samples = [line for line in lines if line.startswith("python ")]
        self.assertEqual(len(samples), 4)

        def fake_fetch(source, query, timeout):
            if source == "github":
                return 1, False, [repo(1)]
            ids = query.split(",") if source == "ids" else ["2401.00003"]
            return (
                len(ids),
                False,
                [dict(id=pid, title="Sample", summary="Example") for pid in ids],
            )

        calls = []
        for line, count in zip(samples, [1, 1, 1, 3]):
            argv = shlex.split(line.replace("ID1,ID2", "2401.00001,2401.00002"))
            self.assertEqual(argv[4], "<技能目录>/scripts/batch_search.py")
            with (
                self.subTest(command=line),
                patch.object(sys, "argv", argv[4:]),
                patch.object(sys, "stdout", io.StringIO()) as output,
                patch.object(batch, "fetch", side_effect=fake_fetch) as fetch,
                patch.object(batch, "verify", return_value={"excerpt": "ok"}) as verify,
            ):
                self.assertEqual(batch.main(), 0)
                self.assertIn(f"requests={count}/{count} ", output.getvalue())
                calls.extend(c.args[:2] for c in fetch.call_args_list)
                calls.extend(("readme", c.args[0]["id"]) for c in verify.call_args_list)
        self.assertEqual(len(calls), 6)
        self.assertEqual(len(set(calls)), 6)

    def test_evidence_boundary(self):
        with (
            patch.object(batch, "fetch", return_value=(2, False, [repo(1), repo(2)])),
            patch.object(batch, "verify", side_effect=TimeoutError),
        ):
            r = batch.search([("github", "tool")], budget=2, check=1)
        self.assertEqual((r["requests"], r["unique"]), (2, 2))
        self.assertTrue(r["partial"])
        self.assertIn("TimeoutError", batch.render(r))
        self.assertEqual(r["checks"][0]["parent_id"], r["run_id"])

    def test_no_auth_status_or_retry(self):
        with (
            patch("github_search.shutil.which", return_value="gh"),
            patch(
                "github_search.subprocess.run",
                return_value=SimpleNamespace(returncode=1, stderr=b"HTTP 403"),
            ) as gh,
            patch("github_search.urlopen") as fallback,
        ):
            with self.assertRaises(HTTPError):
                github_search.page("a", 0, 50, SimpleNamespace(timeout=4, sort=None))
            self.assertEqual(gh.call_count, 1)
            self.assertEqual(gh.call_args.args[0][1], "api")
            fallback.assert_not_called()
