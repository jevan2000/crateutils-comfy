"""Font nodes: pick a library font, and say which families it replaces.

The SVG Page node draws text in the fonts the document names. These two nodes let
a workflow overrule that: ``Font`` picks one face from the font folder, and
``Font Select`` says which families in the document that face replaces.

The replacement itself happens in the browser, because the browser is the
renderer (see ``nodes_svg``). These nodes only carry the decision: a face, and a
list of family names.
"""

from __future__ import annotations

from comfy_api.latest import IO

from . import fonts as fontlib
from .nodes_triggers import ROOT

CAT = f"{ROOT}/Fonts"

# A face (one entry of the font folder) and a list of rules. Custom io_types are
# compared by name, so nodes_svg can declare the same types without sharing a class.
FONT = IO.Custom("CUC_FONT")
FONT_MAP = IO.Custom("CUC_FONT_MAP")

# A line of "*" in `replace` stands for every font in the page; the browser expands it.


def _root():
    from . import comfy_glue

    return fontlib.folder(comfy_glue.user_dir() / "config.json")


def _options() -> list[str]:
    """The dropdown, built once when the node is registered.

    A font added to the folder later shows up after a ComfyUI restart, the same as
    the rest of the config. Building the schema must never fail: a node that
    cannot be registered is worse than one with an empty dropdown.
    """
    try:
        return fontlib.face_options(_root())
    except Exception:
        return [fontlib.NO_FOLDER_OPTION]


class CUCFont(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        options = _options()
        return IO.Schema(
            node_id="CUCFont", display_name="Font", category=CAT,
            search_aliases=["font", "typeface", "face", "font family"],
            description="Pick a font from the CrateUtils-Comfy font folder and show it on the node. "
                        "Connect it to a Font Select node to draw an SVG's text in it. The preview is "
                        "drawn by the browser with the font's own bytes, so it is the face you will get.",
            inputs=[
                IO.Combo.Input("face", options=options, default=options[0],
                               tooltip="Every font in the font folder, as family and style. The font "
                                       "folder is \"fonts_folder\" in the CrateUtils-Comfy config"),
            ],
            outputs=[FONT.Output(display_name="font",
                                 tooltip="This face; connect it to Font Select")],
        )

    @classmethod
    def execute(cls, face):
        found = fontlib.find_face(_root(), face)
        if found is None:
            raise ValueError(f"{face} is not in the font folder. Add the font to the folder named in "
                             f"\"fonts_folder\", then restart ComfyUI, or pick another face.")
        return IO.NodeOutput(found)


class CUCFontSelect(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="CUCFontSelect", display_name="Font Select", category=CAT,
            search_aliases=["font", "replace font", "substitute font", "override font"],
            description="Say which fonts in an SVG are drawn in the connected font instead. One family "
                        "per line, or * for every font in the page. Connect the result to an SVG Page "
                        "node's font_map input. Chain another Font Select into \"more\" to use a second "
                        "font; the node nearer the page wins for a family named twice.",
            inputs=[
                FONT.Input("font", tooltip="The font to draw with: connect a Font node here"),
                IO.String.Input("replace", default="", multiline=True,
                                tooltip="The font families to replace, one per line, exactly as the SVG "
                                        "names them. Use * to replace every font in the page. Leave empty "
                                        "to change nothing and only pass \"more\" through"),
                IO.String.Input("svg_path", default="", optional=True,
                                tooltip="Optional, only for the hint: point it at the SVG and the node "
                                        "lists the font families that file uses, so you can copy them. "
                                        "It does not affect what the node does"),
                FONT_MAP.Input("more", optional=True,
                               tooltip="Chain another Font Select here to use a second font"),
            ],
            outputs=[FONT_MAP.Output(display_name="font map",
                                     tooltip="Connect to an SVG Page node's font_map input")],
        )

    @classmethod
    def execute(cls, font, replace="", svg_path="", more=None):
        rules = fontlib.parse_rules(replace, font)
        return IO.NodeOutput(fontlib.merge(more, rules))


NODES = [CUCFont, CUCFontSelect]
