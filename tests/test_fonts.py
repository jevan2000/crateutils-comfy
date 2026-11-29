"""Library fonts: the list, the bytes and the containment rules (no ComfyUI needed).

    python -m unittest discover -s tests -v

The fixture is a subset of Passion One (SIL Open Font License, see
``fixtures/PassionOne-OFL.txt``): small enough to commit, real enough that the
family, weight and italic flags come from an actual font and not from a mock.
"""

import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crateutils_comfy import fonts  # noqa: E402

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures" / "PassionOne-Regular-subset.ttf"


def write_config(directory: Path, **values) -> Path:
    f = directory / "config.json"
    f.write_text(json.dumps(values), encoding="utf-8")
    return f


class Folder(unittest.TestCase):
    def setUp(self):
        fonts._CACHE.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.lib = self.dir / "fonts"
        (self.lib / "ofl" / "PassionOne").mkdir(parents=True)
        shutil.copy(FIXTURE, self.lib / "ofl" / "PassionOne" / "PassionOne-Regular.ttf")
        self.cfg = write_config(self.dir, fonts_folder=str(self.lib))

    def tearDown(self):
        fonts._CACHE.clear()
        self.tmp.cleanup()


class Listing(Folder):
    def test_list_is_relative(self):
        status, body = fonts.list_payload(self.cfg)
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)
        item = body["fonts"][0]
        self.assertEqual(item["file"], "ofl/PassionOne/PassionOne-Regular.ttf")
        self.assertFalse(Path(item["file"]).is_absolute())
        self.assertNotIn(":", item["file"])              # no drive letter
        self.assertNotIn(str(self.dir), item["file"])    # no host layout
        self.assertNotIn(str(self.lib), item["file"])

    def test_family_and_weight_parse(self):
        _, body = fonts.list_payload(self.cfg)
        item = body["fonts"][0]
        self.assertEqual(item["family"], "Passion One")
        self.assertEqual(item["weight"], 400)
        self.assertEqual(item["style"], "Regular")
        self.assertFalse(item["italic"])
        self.assertFalse(item["variable"])
        self.assertGreater(item["bytes"], 1000)

    def test_without_fonttools_the_answer_is_the_same(self):
        with mock.patch.object(fonts, "_with_fonttools", side_effect=ImportError("no fontTools")):
            _, body = fonts.list_payload(self.cfg)
        self.assertEqual(body["fonts"][0]["family"], "Passion One")
        self.assertEqual(body["fonts"][0]["weight"], 400)
        self.assertEqual(body["fonts"][0]["style"], "Regular")

    def test_unreadable_file_does_not_poison_the_list(self):
        (self.lib / "ofl" / "PassionOne" / "broken.otf").write_bytes(b"")
        status, body = fonts.list_payload(self.cfg)
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)  # the good font is still there
        self.assertEqual(body["fonts"][0]["family"], "Passion One")
        self.assertIn("broken.otf", body["note"])

    def test_staging_folders_are_left_out(self):
        staging = self.lib / "_incoming" / "2026-01-01" / "PassionOne"
        staging.mkdir(parents=True)
        shutil.copy(FIXTURE, staging / "PassionOne-Regular.ttf")
        _, body = fonts.list_payload(self.cfg)
        self.assertEqual(body["count"], 1)
        self.assertTrue(all("_incoming" not in f["file"] for f in body["fonts"]))

    def test_the_same_face_in_two_folders_is_listed_once(self):
        second = self.lib / "condensed_display" / "fonts_condensed" / "PassionOne"
        second.mkdir(parents=True)
        shutil.copy(FIXTURE, second / "PassionOne-Regular.ttf")
        _, body = fonts.list_payload(self.cfg)
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["fonts"][0]["file"], "ofl/PassionOne/PassionOne-Regular.ttf")
        self.assertIn("duplicate", body["note"])

    def test_unconfigured_is_not_an_error(self):
        status, body = fonts.list_payload(write_config(self.dir))
        self.assertEqual(status, 200)  # not 400, not 500: "not set up" is not "broken"
        self.assertEqual(body["fonts"], [])
        self.assertEqual(body["count"], 0)
        self.assertIn("fonts_folder", body["note"])

    def test_a_missing_folder_is_reported_plainly(self):
        cfg = write_config(self.dir, fonts_folder=str(self.dir / "nope"))
        status, body = fonts.list_payload(cfg)
        self.assertEqual(status, 200)
        self.assertEqual(body["fonts"], [])
        self.assertIn("does not exist", body["note"])

    def test_broken_config_says_so(self):
        cfg = self.dir / "config.json"
        cfg.write_text("{not json", encoding="utf-8")
        status, body = fonts.list_payload(cfg)
        self.assertEqual(status, 400)
        self.assertIn("not valid JSON", body["error"])


class Signature(Folder):
    def test_signature_is_stable_and_short(self):
        first = fonts.signature(self.lib)
        self.assertEqual(first, fonts.signature(self.lib))
        self.assertEqual(len(first), 16)

    def test_adding_a_font_changes_the_signature(self):
        before = fonts.signature(self.lib)
        shutil.copy(FIXTURE, self.lib / "ofl" / "PassionOne" / "Second.ttf")
        self.assertNotEqual(before, fonts.signature(self.lib))

    def test_no_folder_has_no_signature(self):
        self.assertEqual(fonts.signature(None), "")


class Bytes(Folder):
    def test_the_file_is_served_with_a_font_type(self):
        status, headers, body = fonts.font_payload(self.cfg, "ofl/PassionOne/PassionOne-Regular.ttf")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "font/ttf")
        self.assertIn("immutable", headers["Cache-Control"])
        self.assertEqual(body, FIXTURE.read_bytes())

    def test_base64_is_offered_so_the_page_need_not_encode_it(self):
        import base64

        status, headers, body = fonts.font_payload(
            self.cfg, "ofl/PassionOne/PassionOne-Regular.ttf", as_b64=True)
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(base64.b64decode(body), FIXTURE.read_bytes())

    def test_a_missing_file_is_404(self):
        status, _, body = fonts.font_payload(self.cfg, "ofl/Nope/Nope.ttf")
        self.assertEqual(status, 404)
        self.assertIn(b"not in the fonts folder", body)

    def test_traversal_is_refused_and_the_path_is_not_echoed(self):
        # A backslash counts as a separator on every platform, so a Windows-style
        # traversal is refused on Linux too rather than read as one odd file name.
        for attempt in ("../../etc/passwd", "..\\..\\windows\\win.ini",
                        "..\\..\\..\\secret", str(self.dir / "config.json"),
                        "ofl/../../config.json"):
            status, _, body = fonts.font_payload(self.cfg, attempt)
            self.assertEqual(status, 403, attempt)
            text = body.decode().lower()
            self.assertNotIn(str(self.dir).lower(), text)
            self.assertNotIn("passwd", text)
            self.assertNotIn("win.ini", text)
            self.assertNotIn("secret", text)

    def test_a_non_font_file_is_refused(self):
        (self.lib / "notes.txt").write_text("hello", encoding="utf-8")
        status, _, body = fonts.font_payload(self.cfg, "notes.txt")
        self.assertEqual(status, 403)
        self.assertIn(b".ttf and .otf", body)
        self.assertNotIn(b"notes.txt", body)  # the name is not echoed back

    def test_unconfigured_reading_says_what_to_do(self):
        status, _, body = fonts.font_payload(write_config(self.dir), "a.ttf")
        self.assertEqual(status, 403)
        self.assertIn(b"fonts_folder", body)


class PlainEnglish(Folder):
    """Every refusal must be a sentence a user can act on, never a traceback."""

    def bodies(self):
        out = [fonts.font_payload(self.cfg, bad)[2] for bad in
               ("", "../../x", "ofl/../../config.json", "notes.txt", "ofl/Nope.ttf")]
        out.append(json.dumps(fonts.list_payload(write_config(self.dir))[1]).encode())
        return [b.decode() for b in out]

    def test_no_tracebacks_or_bare_exception_names(self):
        for text in self.bodies():
            for bad in ("Traceback", "KeyError", "ValueError", "TypeError", "NoneType"):
                self.assertNotIn(bad, text)

    def test_every_message_ends_in_a_sentence(self):
        for text in self.bodies():
            message = json.loads(text).get("error") or json.loads(text).get("note")
            if not message:
                continue
            self.assertTrue(message[0].isupper() or message[0].isdigit(), message)
            self.assertTrue(message.rstrip().endswith("."), message)


# ---------------------------------------------------------------- the node


class FakeIO:
    """Just enough of comfy_api.latest.IO to read CUCSvgPage.define_schema()."""

    def __init__(self):
        self.calls = []
        outer = self

        class Kind:
            def __init__(self, kind):
                self.kind = kind

            def __call__(self, *args, **kwargs):
                outer.calls.append({"kind": self.kind, "args": args, "kwargs": kwargs})
                return {"kind": self.kind, "args": args, "kwargs": kwargs}

        class Types:
            def __init__(self, type_name):
                self.type_name = type_name

            def __getattr__(self, name):
                if name == "Output":
                    return Kind("output.Output")
                return Kind(f"input.{self.type_name}.{name}")

        for name in ("String", "Int", "Combo", "Boolean", "Float", "Image", "Mask"):
            setattr(self, name, Types(name))

    def Schema(self, **kwargs):
        self.schema = kwargs
        return kwargs

    def Custom(self, io_type):
        outer = self

        class CustomType:
            @staticmethod
            def Input(*args, **kwargs):
                outer.calls.append({"kind": f"input.{io_type}", "args": args, "kwargs": kwargs})
                return {"kind": f"input.{io_type}", "args": args, "kwargs": kwargs}

            @staticmethod
            def Output(*args, **kwargs):
                outer.calls.append({"kind": f"output.{io_type}", "args": args, "kwargs": kwargs})
                return {"kind": f"output.{io_type}", "args": args, "kwargs": kwargs}

        return CustomType

    def __getattr__(self, name):
        # ComfyNode, and anything else the node class subclasses
        return type(name, (), {})

    def inputs(self):
        return [c for c in self.calls if c["kind"].startswith("input.")]

    def outputs(self):
        return [c["kind"].split(".", 1)[1] for c in self.calls if c["kind"].startswith("output.")]

    def names(self):
        return [c["args"][0] for c in self.inputs() if c["args"]]


class Widget(unittest.TestCase):
    """`fonts` and `font_map` are appended, so a workflow saved before them still loads."""

    ORIGINAL = ["svg_path", "page", "page_label", "width", "height", "background"]
    io = None
    nodes_svg = None

    @classmethod
    def setUpClass(cls):
        cls.io = FakeIO()
        stub = types.ModuleType("comfy_api.latest")
        stub.IO = cls.io
        stub.UI = types.ModuleType("comfy_api.latest.UI")
        cls.saved = {k: sys.modules.get(k) for k in
                     ("comfy_api", "comfy_api.latest", "crateutils_comfy.nodes_svg",
                      "crateutils_comfy.nodes_fonts")}
        sys.modules["comfy_api"] = types.ModuleType("comfy_api")
        sys.modules["comfy_api.latest"] = stub
        sys.modules.pop("crateutils_comfy.nodes_svg", None)
        sys.modules.pop("crateutils_comfy.nodes_fonts", None)
        from crateutils_comfy import nodes_fonts, nodes_svg

        cls.nodes_svg = nodes_svg
        cls.nodes_fonts = nodes_fonts

    @classmethod
    def tearDownClass(cls):
        for k, v in cls.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def setUp(self):
        self.io.calls.clear()
        self.nodes_svg.CUCSvgPage.define_schema()

    def test_the_original_six_keep_their_order(self):
        self.assertEqual(self.io.names()[:6], self.ORIGINAL)

    def test_fonts_and_the_map_are_appended_last(self):
        self.assertEqual(self.io.names(), self.ORIGINAL + ["fonts", "font_map"])
        fonts_input = [c for c in self.io.inputs() if c["args"][0] == "fonts"][0]
        self.assertEqual(fonts_input["kind"], "input.Combo.Input")
        self.assertEqual(fonts_input["kwargs"]["default"], "as drawn")
        self.assertIn("as drawn", fonts_input["kwargs"]["options"])
        self.assertTrue(fonts_input["kwargs"]["tooltip"])
        map_input = [c for c in self.io.inputs() if c["args"][0] == "font_map"][0]
        self.assertEqual(map_input["kind"], "input.CUC_FONT_MAP")
        self.assertTrue(map_input["kwargs"]["optional"])

    def test_the_font_node_offers_a_face_and_returns_it(self):
        self.io.calls.clear()
        self.nodes_fonts.CUCFont.define_schema()
        names = self.io.names()
        self.assertEqual(names, ["face"])
        combo = [c for c in self.io.inputs() if c["args"][0] == "face"][0]
        self.assertEqual(combo["kind"], "input.Combo.Input")
        # no fonts_folder here, so the dropdown must still have something in it
        self.assertEqual(combo["kwargs"]["options"], [fonts.NO_FOLDER_OPTION])
        self.assertEqual(self.io.outputs(), ["CUC_FONT"])

    def test_the_select_node_takes_a_font_and_lists_what_it_replaces(self):
        self.io.calls.clear()
        self.nodes_fonts.CUCFontSelect.define_schema()
        self.assertEqual(self.io.names(), ["font", "replace", "svg_path", "more"])
        kinds = {c["args"][0]: c["kind"] for c in self.io.inputs()}
        self.assertEqual(kinds["font"], "input.CUC_FONT")
        self.assertEqual(kinds["more"], "input.CUC_FONT_MAP")
        self.assertEqual(self.io.outputs(), ["CUC_FONT_MAP"])


# ---------------------------------------------------------------- substitution


class Rules(unittest.TestCase):
    FACE = {"file": "commercial/Anton/Anton-Regular.ttf", "family": "Anton",
            "label": "Anton — Regular"}

    def test_one_rule_per_line(self):
        rules = fonts.parse_rules("Montserrat\nPlayfair Display", self.FACE)
        self.assertEqual([r["family"] for r in rules], ["Montserrat", "Playfair Display"])
        self.assertTrue(all(r["file"] == self.FACE["file"] for r in rules))

    def test_blank_lines_and_whitespace_are_ignored(self):
        rules = fonts.parse_rules("  Montserrat  \n\n\t\n", self.FACE)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["family"], "Montserrat")

    def test_quotes_around_a_family_are_stripped(self):
        for text in ('"Montserrat"', "'Montserrat'"):
            self.assertEqual(fonts.parse_rules(text, self.FACE)[0]["family"], "Montserrat")

    def test_the_same_family_twice_is_one_rule(self):
        rules = fonts.parse_rules("Montserrat\nMONTserrat\nmontserrat", self.FACE)
        self.assertEqual(len(rules), 1)

    def test_a_star_means_every_font(self):
        rules = fonts.parse_rules("*", self.FACE)
        self.assertEqual(rules[0]["family"], "*")

    def test_no_font_connected_is_an_error_a_person_can_act_on(self):
        with self.assertRaises(ValueError) as e:
            fonts.parse_rules("Montserrat", {})
        self.assertIn("Connect a Font node", str(e.exception))

    def test_empty_text_is_an_empty_map(self):
        self.assertEqual(fonts.parse_rules("", self.FACE), [])

    def test_chaining_lets_the_nearer_node_win(self):
        first = fonts.merge([{"family": "Montserrat", "file": "a.ttf"}],
                            [{"family": "montserrat", "file": "b.ttf"}])
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["file"], "b.ttf")

    def test_chaining_keeps_families_that_do_not_clash(self):
        merged = fonts.merge([{"family": "Montserrat", "file": "a.ttf"}],
                             [{"family": "Playfair Display", "file": "b.ttf"}])
        self.assertEqual([r["family"] for r in merged], ["Montserrat", "Playfair Display"])

    def test_merging_with_nothing_changes_nothing(self):
        rules = [{"family": "Montserrat", "file": "a.ttf"}]
        self.assertEqual(fonts.merge(None, rules), rules)
        self.assertEqual(fonts.merge(rules, None), rules)


class MapHash(unittest.TestCase):
    def test_no_map_is_all_zeroes(self):
        self.assertEqual(fonts.map_hash([]), "00000000")
        self.assertEqual(fonts.map_hash(None), "00000000")

    def test_the_hash_is_eight_hex_digits(self):
        h = fonts.map_hash([{"family": "Montserrat", "file": "a.ttf"}])
        self.assertRegex(h, r"^[0-9a-f]{8}$")

    def test_case_does_not_change_the_hash(self):
        self.assertEqual(fonts.map_hash([{"family": "Montserrat", "file": "a.ttf"}]),
                         fonts.map_hash([{"family": "MONTSERRAT", "file": "a.ttf"}]))

    def test_order_does_not_change_the_hash(self):
        a = {"family": "A", "file": "a.ttf"}
        b = {"family": "B", "file": "b.ttf"}
        self.assertEqual(fonts.map_hash([a, b]), fonts.map_hash([b, a]))

    def test_a_different_target_changes_the_hash(self):
        self.assertNotEqual(fonts.map_hash([{"family": "A", "file": "a.ttf"}]),
                            fonts.map_hash([{"family": "A", "file": "b.ttf"}]))

    def test_the_frontend_can_compute_the_same_value(self):
        # Pinned: web/crateutils_comfy.js builds "family=file" lines, sorts them and
        # runs FNV-1a over the UTF-8 bytes. Verified in node that it gives the same
        # value. If this moves, both sides must move.
        rules = [{"family": "Montserrat", "file": "commercial/Montserrat/Montserrat-Bold.ttf"}]
        self.assertEqual(fonts.map_hash(rules), "43039001")


# ---------------------------------------------------------------- style groups


class Groups(Folder):
    """The style groups the Font node's menu shows."""

    def catalog(self, **entries):
        data = [{"path": str(self.lib / "ofl" / "PassionOne" / "PassionOne-Regular.ttf"),
                 "family": "Passion One", "category": entries.get("category", "display")}]
        (self.lib / fonts.CATALOG_NAME).write_text(json.dumps(data), encoding="utf-8")
        fonts._CACHE.clear()
        return data

    def test_the_catalog_is_read_as_relative_paths(self):
        self.catalog()
        by_file, by_family = fonts.catalog_categories(self.lib)
        self.assertEqual(by_file, {"ofl/PassionOne/PassionOne-Regular.ttf": "display"})
        self.assertEqual(by_family, {"passion one": "display"})

    def test_a_missing_catalog_is_not_an_error(self):
        self.assertEqual(fonts.catalog_categories(self.lib), ({}, {}))
        self.assertEqual(fonts.catalog_stamp(self.lib), "")

    def test_a_broken_catalog_is_not_an_error(self):
        (self.lib / fonts.CATALOG_NAME).write_text("{not json", encoding="utf-8")
        self.assertEqual(fonts.catalog_categories(self.lib), ({}, {}))

    def test_unknown_categories_in_the_catalog_are_ignored(self):
        data = [{"path": str(self.lib / "ofl" / "PassionOne" / "PassionOne-Regular.ttf"),
                 "family": "Passion One", "category": "chartreuse"}]
        (self.lib / fonts.CATALOG_NAME).write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(fonts.catalog_categories(self.lib), ({}, {}))

    def test_the_catalog_decides_the_group(self):
        self.catalog(category="script")
        _, body = fonts.list_payload(self.cfg)
        self.assertEqual(body["fonts"][0]["category"], "script")

    def test_a_copy_in_another_folder_inherits_the_family(self):
        self.catalog(category="serif")
        second = self.lib / "condensed_display" / "fonts_condensed" / "PassionTwo"
        second.mkdir(parents=True)
        shutil.copy(FIXTURE, second / "PassionTwo-Regular.ttf")
        # same file, different family name in the path; the catalog only knows "Passion One"
        by_file, by_family = fonts.catalog_categories(self.lib)
        self.assertEqual(fonts.group_for("Passion One", "elsewhere/x.ttf", (by_file, by_family)), "serif")
        self.assertEqual(fonts.group_for("Something Else", "elsewhere/x.ttf", (by_file, by_family)), "other")

    def test_the_family_name_is_guessed_when_the_catalog_does_not_know_it(self):
        empty = ({}, {})
        self.assertEqual(fonts.group_for("JetBrains Mono", "a.ttf", empty), "mono")
        self.assertEqual(fonts.group_for("Dancing Script", "a.ttf", empty), "script")
        self.assertEqual(fonts.group_for("Zilla Slab", "a.ttf", empty), "slab")
        self.assertEqual(fonts.group_for("Playfair Display", "a.ttf", empty), "serif")
        self.assertEqual(fonts.group_for("Anton", "a.ttf", empty), "display")
        self.assertEqual(fonts.group_for("Urbanist", "a.ttf", empty), "other")

    def test_a_family_name_match_beats_a_keyword_guess(self):
        by_family = {"barlow condensed": "sans"}
        self.assertEqual(fonts.group_for("Barlow Condensed", "x.ttf", ({}, by_family)), "sans")

    def test_every_face_lands_in_a_known_group(self):
        _, body = fonts.list_payload(self.cfg)
        for face in body["fonts"]:
            self.assertIn(face["category"], fonts.GROUPS)

    def test_groups_are_ordered_and_only_hold_faces_that_exist(self):
        _, body = fonts.list_payload(self.cfg)
        keys = [g["key"] for g in body["groups"]]
        self.assertEqual(keys, [k for k in fonts.GROUPS if k in keys])
        self.assertTrue(all(g["fonts"] for g in body["groups"]))

    def test_editing_the_catalog_rebuilds_the_listing(self):
        self.catalog(category="display")
        _, first = fonts.list_payload(self.cfg)
        self.assertEqual(first["fonts"][0]["category"], "display")
        self.catalog(category="script")
        _, second = fonts.list_payload(self.cfg)
        self.assertEqual(second["fonts"][0]["category"], "script")

    def test_the_catalog_does_not_change_the_render_signature(self):
        before = fonts.signature(self.lib)
        self.catalog(category="script")
        self.assertEqual(before, fonts.signature(self.lib))


if __name__ == "__main__":
    unittest.main()
