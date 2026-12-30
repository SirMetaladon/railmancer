import bisect
import os, re, math, sys
from railmancer import tools, vmfpy, settings

# Interface between VMFs as a file type and the system of blocks, entities, etc. Intended to be generic.

Brushes: list = []
# Parallel to Brushes. None means the solid is not in a sector group.
Brush_Group_Keys: list = []
# sector id -> group id string, filled when assemble allocates ids.
Sector_Group_IDs: dict = {}
Brush_Entites: list = []
Entities: list = []


# Handler function that makes Brushes a global list.
def add_brush(Brush, group_key=None):

    global Brushes, Brush_Group_Keys

    Flag = 0

    # Index 5 is the second Z. The old loop stopped at 4, so a brush
    # could hang out the bottom of the map and still be kept.
    for x in range(0, 6):
        if abs(Brush[x]) > 16384:
            Flag = 1

    if Flag == 0:
        # Tests and callers clear Brushes directly. Drop stale keys with it.
        if not Brushes:
            Brush_Group_Keys = []
        Brushes += [Brush]
        Brush_Group_Keys += [group_key]


def add_entity(Ent):

    global Entities
    Entities += [Ent]


# Handler function that makes Brush Entities a global list.
def add_brush_entity(Object):

    global Brush_Entites

    try:

        Brush_Entites += [Object]

    except:

        Brush_Entites = [Object]


# I don't know if I used this? I think this was related to Regex that handled track VMF functions, but I think I didn't use it.
def re_id(original_string, replacement):

    # looking for "id" "00000" where the zeroes are any number
    pattern = r'"id" "\d+"'

    replacement_string = f'"id" "{replacement}"'
    return re.sub(pattern, replacement_string, original_string)


# Returns a prefilled dictionary with position, model, angle.
def blank_entity(Pos, MDL, Ang):

    return {
        "pos": Pos,
        "mdl": MDL,
        "ang": Ang,
    }


# Iterator that returns an unused ID
def get_ID():

    global ID
    ID += 1
    return str(ID)


# From a list-brush object, compile all the information together to make a brush-string ready for assembly in to the final VMF.
def brush(Brush: list, group_id=None):

    global ID

    if Brush[0] > Brush[1]:
        Brush.insert(0, Brush[1])
        Brush.pop(2)

    if Brush[2] < Brush[3]:
        Brush.insert(2, Brush[3])
        Brush.pop(4)

    if Brush[4] < Brush[5]:
        Brush.insert(4, Brush[5])
        Brush.pop(6)

    Displacement = ""
    Class = ""

    if Brush[6] == "wall":
        Top_Texture = "TOOLS/TOOLSNODRAW"
        Bottom_Texture = "TOOLS/TOOLSNODRAW"
        Negative_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_Y_Texture = "TOOLS/TOOLSNODRAW"
        Negative_Y_Texture = "TOOLS/TOOLSNODRAW"

    elif Brush[6] == "ceiling":
        Top_Texture = "TOOLS/TOOLSNODRAW"
        Bottom_Texture = "tools/toolsskybox"
        Negative_X_Texture = "tools/toolsskybox"
        Positive_X_Texture = "tools/toolsskybox"
        Positive_Y_Texture = "tools/toolsskybox"
        Negative_Y_Texture = "tools/toolsskybox"

    elif Brush[6] == "floor":
        Top_Texture = "TOOLS/TOOLSNODRAW"
        Bottom_Texture = "TOOLS/TOOLSNODRAW"
        Negative_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_Y_Texture = "TOOLS/TOOLSNODRAW"
        Negative_Y_Texture = "TOOLS/TOOLSNODRAW"

    elif Brush[6] == "displacement":
        Displacement = Brush[8]
        # grassy: cp_mountainlab/nature/groundtograss001
        Top_Texture = Brush[7]
        Bottom_Texture = "TOOLS/TOOLSNODRAW"
        Negative_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_X_Texture = "TOOLS/TOOLSNODRAW"
        Positive_Y_Texture = "TOOLS/TOOLSNODRAW"
        Negative_Y_Texture = "TOOLS/TOOLSNODRAW"

    elif Brush[6] == "viscluster":
        Top_Texture = "TOOLS/TOOLSTRIGGER"
        Bottom_Texture = "TOOLS/TOOLSTRIGGER"
        Negative_X_Texture = "TOOLS/TOOLSTRIGGER"
        Positive_X_Texture = "TOOLS/TOOLSTRIGGER"
        Positive_Y_Texture = "TOOLS/TOOLSTRIGGER"
        Negative_Y_Texture = "TOOLS/TOOLSTRIGGER"
        Class = '''"classname" "func_viscluster"'''

    elif Brush[6] == "trigger":
        Top_Texture = "TOOLS/TOOLSTRIGGER"
        Bottom_Texture = "TOOLS/TOOLSTRIGGER"
        Negative_X_Texture = "TOOLS/TOOLSTRIGGER"
        Positive_X_Texture = "TOOLS/TOOLSTRIGGER"
        Positive_Y_Texture = "TOOLS/TOOLSTRIGGER"
        Negative_Y_Texture = "TOOLS/TOOLSTRIGGER"

    elif Brush[6] == "faces":
        # Keys are world faces after the min/max sort above.
        faces = Brush[7] if len(Brush) > 7 and isinstance(Brush[7], dict) else {}
        nodraw = "TOOLS/TOOLSNODRAW"
        Top_Texture = faces.get("top", nodraw)
        Bottom_Texture = faces.get("bottom", nodraw)
        Negative_X_Texture = faces.get("nx", nodraw)
        Positive_X_Texture = faces.get("px", nodraw)
        Positive_Y_Texture = faces.get("py", nodraw)
        Negative_Y_Texture = faces.get("ny", nodraw)

    else:
        Top_Texture = str(Brush[6])
        Bottom_Texture = str(Brush[6])
        Negative_X_Texture = str(Brush[6])
        Positive_X_Texture = str(Brush[6])
        Positive_Y_Texture = str(Brush[6])
        Negative_Y_Texture = str(Brush[6])

    X_Start = str(Brush[0])
    X_End = str(Brush[1])
    Y_Start = str(Brush[2])
    Y_End = str(Brush[3])
    Z_Start = str(Brush[4])
    Z_End = str(Brush[5])

    VisgroupData = ""
    GroupLine = ""
    VisgroupShown = "1"
    if group_id:
        GroupLine = f'\n            "groupid" "{group_id}"'
    if len(Brush) > 9:
        # Explicit id, including the pathfinding cubes on visgroup 24.
        VisgroupData = (
            f'\n                    "visgroupid" "{resolve_visgroup(Brush[9])}"'
        )
        # Trackhammer block solids stay in Blocks and open hidden in Hammer.
        if str(Brush[9]) == VISGROUP_BLOCKS:
            VisgroupShown = "0"
    elif Brush[6] in _TERRAIN_BRUSH_KINDS:
        # Floors, ceilings, sky walls, displacements, visclusters.
        VisgroupData = (
            f'\n                    "visgroupid" "{resolve_visgroup(VISGROUP_TERRAIN)}"'
        )

    # Default axes match the historical solid. A face may override them
    # (the shed door leaf aligns OFFICEDOOR to its own rectangle).
    _face_src = Brush[7] if Brush[6] == "faces" and isinstance(Brush[7], dict) else {}
    _axes = _face_src.get("axes") if isinstance(_face_src, dict) else None
    if not isinstance(_axes, dict):
        _axes = {}

    def _uv(name, default_u, default_v):
        pair = _axes.get(name)
        if pair:
            return pair[0], pair[1]
        return default_u, default_v

    TopU, TopV = _uv("top", "[1 0 0 -0] 0.25", "[0 -1 0 128] 0.25")
    BottomU, BottomV = _uv("bottom", "[-1 0 0 0] 0.25", "[0 -1 0 -0] 0.25")
    NxU, NxV = _uv("nx", "[0 -1 0 -0] 0.25", "[0 0 -1 0] 0.25")
    PxU, PxV = _uv("px", "[0 1 0 0] 0.25", "[0 0 -1 0] 0.25")
    PyU, PyV = _uv("py", "[-1 0 0 0] 0.25", "[0 0 -1 0] 0.25")
    NyU, NyV = _uv("ny", "[1 0 0 -0] 0.25", "[0 0 -1 0] 0.25")

    return f"""
    {Class}
    solid
    {{
        "id" "{get_ID()}"
        side
         {{
            "id" "{get_ID()}"
            "plane" "({X_Start} {Y_Start} {Z_Start}) ({X_End} {Y_Start} {Z_Start}) ({X_End} {Y_End} {Z_Start})"
            vertices_plus
            {{
                "v" "{X_Start} {Y_Start} {Z_Start}"
                "v" "{X_End} {Y_Start} {Z_Start}"
                "v" "{X_End} {Y_End} {Z_Start}"
                "v" "{X_Start} {Y_End} {Z_Start}"
            }}
            "material" "{Top_Texture}"
            "uaxis" "{TopU}"
            "vaxis" "{TopV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"{Displacement}
        }}
        side
        {{
            "id" "{get_ID()}"
            "plane" "({X_Start} {Y_End} {Z_End}) ({X_End} {Y_End} {Z_End}) ({X_End} {Y_Start} {Z_End})"
            vertices_plus
            {{
                "v" "{X_Start} {Y_End} {Z_End}"
                "v" "{X_End} {Y_End} {Z_End}"
                "v" "{X_End} {Y_Start} {Z_End}"
                "v" "{X_Start} {Y_Start} {Z_End}"
            }}
            "material" "{Bottom_Texture}"
            "uaxis" "{BottomU}"
            "vaxis" "{BottomV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"
        }}
        side
        {{
            "id" "{get_ID()}"
            "plane" "({X_Start} {Y_Start} {Z_Start}) ({X_Start} {Y_End} {Z_Start}) ({X_Start} {Y_End} {Z_End})"
            vertices_plus
            {{
                "v" "{X_Start} {Y_Start} {Z_Start}"
                "v" "{X_Start} {Y_End} {Z_Start}"
                "v" "{X_Start} {Y_End} {Z_End}"
                "v" "{X_Start} {Y_Start} {Z_End}"
            }}
            "material" "{Negative_X_Texture}"
            "uaxis" "{NxU}"
            "vaxis" "{NxV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"
        }}
        side
        {{
            "id" "{get_ID()}"
            "plane" "({X_End} {Y_Start} {Z_End}) ({X_End} {Y_End} {Z_End}) ({X_End} {Y_End} {Z_Start})"
            vertices_plus
            {{
                "v" "{X_End} {Y_Start} {Z_End}"
                "v" "{X_End} {Y_End} {Z_End}"
                "v" "{X_End} {Y_End} {Z_Start}"
                "v" "{X_End} {Y_Start} {Z_Start}"
            }}
            "material" "{Positive_X_Texture}"
            "uaxis" "{PxU}"
            "vaxis" "{PxV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"
        }}
        side
        {{
            "id" "{get_ID()}"
            "plane" "({X_End} {Y_Start} {Z_Start}) ({X_Start} {Y_Start} {Z_Start}) ({X_Start} {Y_Start} {Z_End})"
            vertices_plus
            {{
                "v" "{X_End} {Y_Start} {Z_Start}"
                "v" "{X_Start} {Y_Start} {Z_Start}"
                "v" "{X_Start} {Y_Start} {Z_End}"
                "v" "{X_End} {Y_Start} {Z_End}"
            }}
            "material" "{Positive_Y_Texture}"
            "uaxis" "{PyU}"
            "vaxis" "{PyV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"
        }}
        side
        {{
            "id" "{get_ID()}"
            "plane" "({X_End} {Y_End} {Z_End}) ({X_Start} {Y_End} {Z_End}) ({X_Start} {Y_End} {Z_Start})"
            vertices_plus
            {{
                "v" "{X_End} {Y_End} {Z_End}"
                "v" "{X_Start} {Y_End} {Z_End}"
                "v" "{X_Start} {Y_End} {Z_Start}"
                "v" "{X_End} {Y_End} {Z_Start}"
            }}
            "material" "{Negative_Y_Texture}"
            "uaxis" "{NyU}"
            "vaxis" "{NyV}"
            "rotation" "0"
            "lightmapscale" "128"
            "smoothing_groups" "0"
        }}
        editor
        {{
            "color" "150 150 160"{GroupLine}
            "visgroupshown" "{VisgroupShown}"
            "visgroupautoshown" "{VisgroupShown}"{VisgroupData}
        }}
    }}"""


def add_light_environment():

    # The input's own sun wins when it is actually in the map. A light that
    # exists only inside hidden { } does not, so Railmancer still adds one.
    if base_map is not None and base_map.visible_light:
        return

    add_entity({"classname": "light_environment"})


def _entity_visgroup_data(ent):

    # Imported props carry their file's visgroup ids in "visgroups" and those
    # numbers are written unchanged. Logical ids ("23" and the rest) are what
    # Railmancer code stores, and resolve_visgroup remaps those above the
    # input file. A raw list wins so an imported "23" stays 23 instead of
    # becoming New Track.
    raw = ent.get("visgroups")
    if raw:
        ids = [str(item) for item in raw]
    else:
        ids = []
        if ent.get("visgroup"):
            ids.append(resolve_visgroup(ent.get("visgroup")))
        # Generated Trackhammer props keep New Track and may also join
        # named groups such as signaled and milepost path.
        for item in ent.get("extra_visgroups") or []:
            vis_id = resolve_visgroup(item)
            if vis_id not in ids:
                ids.append(vis_id)
        if not ids:
            return ""
    return "".join(f'\n                    "visgroupid" "{vis_id}"' for vis_id in ids)


def _editor_group(ent):

    if isinstance(ent, dict) and ent.get("groupid"):
        return f'\n                    "groupid" "{ent["groupid"]}"'
    return ""


def linked_stand_line(ent):

    # Handmade maps write this on only one stand. Empty means this stand
    # is the partner, or the pair was not linked.
    name = ent.get("linked_stand") if isinstance(ent, dict) else None
    if not name:
        return ""
    return f'\n                "linked_stand" "{name}"'


# Turns the main list of Entity-list primitives into compiled strings ready for VMF assembly.
def synthesize_entities(Entities):

    EntityString = ""
    global ID

    writing = tools.progress("Formatting entities", len(Entities))
    for index, Ent in enumerate(Entities, 1):
        writing(index)

        if isinstance(Ent, list):
            # throw out uncollapsed entities (from switch stands, in case of lack of compiling them)
            continue

        # A turnout that already had a stand stays in the input file.
        if isinstance(Ent, dict) and Ent.get("kept"):
            continue

        # if Ent.get("raw_entity", False):

        # EntityString += re_id(Ent["raw_entity"], get_ID())
        VisgroupData = _entity_visgroup_data(Ent)

        if Ent.get("classname", False) == "tp3_switch":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_switch"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "animated" "1"
                "collision_dv" "1"
                "collision_mn" "1"
                "derail" "0"
                "disableshadows" "1"
                "gmod_allowtools" "advdupe2 tp3_node_editor tp3_node_chainer tp3_path_configurator"
                "lever" "{Ent.get("lever","misconfigured")}"
                "model" "{Ent.get("mdl","models/props_2fort/frog.mdl")}"
                "skin" "{Ent.get("skin",0)}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "220 30 220"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "tp3_switch_lever_anim":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_switch_lever_anim"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "autoreset" "0"
                "autoscan" "0"
                "behavior" "1"
                "collision_dv" "1"
                "collision_mn" "1"
                "gmod_allowtools" "advdupe2 tp3_node_editor tp3_node_chainer tp3_path_configurator"
                "levertype" "0"
                "locked" "0"
                "model" "{Ent.get("mdl","models/props_2fort/frog.mdl")}"
                "nowire" "0"
                "seq_idle_close" "idle_close"
                "seq_idle_open" "idle_open"
                "seq_throw_close" "throw_close"
                "seq_throw_open" "throw_open"
                "skin" "{Ent.get("skin",0)}"
                "targetname" "{Ent.get("lever","misconfigured")}"
                "targetstate" "{Ent.get("targetstate", "0")}"{linked_stand_line(Ent)}
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "220 30 220"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "info_null":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "info_null"
                "targetname" "{Ent.get("targetname", "marker")}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "255 180 40"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "info_teleport_destination":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "info_teleport_destination"
                "targetname" "{Ent.get("targetname", "warp")}"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "255 180 40"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{_editor_group(Ent)}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "light_environment":
            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "light_environment"
                "_ambient" "116 113 149 300"
                "_ambientHDR" "-1 -1 -1 1"
                "_AmbientScaleHDR" "1"
                "_light" "255 226 196 500"
                "_lightHDR" "-1 -1 -1 1"
                "_lightscaleHDR" "1"
                "angles" "0 60 0"
                "pitch" "-40"
                "SunSpreadAngle" "0"
                "origin" "0 0 300"
                editor
                {{
                    "color" "220 30 220"
                    "visgroupid" "{resolve_visgroup(VISGROUP_LIGHT)}"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"
                    "logicalpos" "[1500 1500]"
                }}
            }}"""

        elif Ent.get("classname", False) == "info_teleport_destination":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "info_teleport_destination"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "targetname" "{Ent.get("targetname", "")}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "220 30 220"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "tp3_signal_block":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_signal_block"
                "targetname" "{Ent.get("targetname", "block")}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                "angles" "0 0 0"
                "blockmode" "{Ent.get("blockmode", 0)}"
                "scaninterval" "{Ent.get("scaninterval", 100)}"
                "hull_lw" "{Ent.get("hull_lw", 96)}"
                "hull_h" "{Ent.get("hull_h", 192)}"
                "hull_offset" "{Ent.get("hull_offset", 0)}"
                editor
                {{
                    "color" "220 60 60"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{_editor_group(Ent)}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "tp3_signal_master":

            NextSignal = ""
            if Ent.get("nextsignal"):
                NextSignal = f'\n                "nextsignal" "{Ent.get("nextsignal")}"'
            Extra = ""
            if Ent.get("tags"):
                Extra += f'\n                "tags" "{Ent.get("tags")}"'
            if Ent.get("slave_1"):
                Extra += f'\n                "slave_1" "{Ent.get("slave_1")}"'
            if Ent.get("slave_2"):
                Extra += f'\n                "slave_2" "{Ent.get("slave_2")}"'
            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_signal_master"
                "targetname" "{Ent.get("targetname", "signal")}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "model" "{Ent.get("mdl", "")}"
                "skin" "{Ent.get("skin", 0)}"
                "bodygroups" "{Ent.get("bodygroups", "0")}"
                "sysname" "{Ent.get("sysname", "")}"
                "sigtype" "{Ent.get("sigtype", "")}"
                "block" "{Ent.get("block", "")}"{NextSignal}{Extra}
                "automatic" "{Ent.get("automatic", 1)}"
                "ctc_state" "{Ent.get("ctc_state", 2)}"
                "interlock" "{Ent.get("interlock", 0)}"
                "dn_powered" "{Ent.get("dn_powered", 2)}"
                "up_powered" "{Ent.get("up_powered", 0)}"
                "cs_pos" "{Ent.get("cs_pos", "0 0 0")}"
                "gmod_allowtools" "wire_adv wire_debugger tp3_path_configurator"
                editor
                {{
                    "color" "220 60 60"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{_editor_group(Ent)}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "tp3_signal_slave":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_signal_slave"
                "targetname" "{Ent.get("targetname", "signal")}"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "model" "{Ent.get("mdl", "")}"
                "skin" "{Ent.get("skin", 0)}"
                "bodygroups" "{Ent.get("bodygroups", "0")}"
                editor
                {{
                    "color" "220 60 60"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{_editor_group(Ent)}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        elif Ent.get("classname", False) == "tp3_sign_world":

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "tp3_sign_world"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"
                "spawnflags" "0"
                "text" "{Ent.get("text", "")}"
                "text_align_h" "0"
                "text_align_v" "0"
                "text_color" "25 25 25 230"
                "text_color2" "50 50 50 150"
                "text_font" "Impact"
                "text_offset" "0"
                "text_outw" "4"
                "text_res" "128"
                "text_size" "10"
                "text_weight" "1500"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                editor
                {{
                    "color" "255 180 40"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{_editor_group(Ent)}
                    "logicalpos" "[0 0]"
                }}
            }}"""

        else:  # implied if you don't recognize the class or prop_static

            Shadows = ""
            if Ent.get("shadows", None) == "noself":
                Shadows = '''"disableselfshadowing" "1"
	                            "disableshadows" "1"'''

            GroupData = ""
            if Ent.get("groupid"):
                GroupData = f'\n                    "groupid" "{Ent.get("groupid")}"'

            TargetName = ""
            if Ent.get("targetname"):
                TargetName = f'\n                "targetname" "{Ent.get("targetname")}"'

            EntityString += f"""entity
            {{
                "id" "{get_ID()}"
                "classname" "prop_static"
                "angles" "{Ent["ang"][0]} {Ent["ang"][1]} {Ent["ang"][2]}"{TargetName}
                "fademindist" "-1"
                "fadescale" "1"
                "model" "{Ent.get("mdl","models/props_2fort/frog.mdl")}"
                "skin" "{Ent.get("skin",0)}"
                "solid" "6"
                "origin" "{Ent["pos"][0]} {Ent["pos"][1]} {Ent["pos"][2]}"
                {Shadows}
                "disablevertexlighting" "{Ent.get("disablevertexlighting",0)}"
                editor
                {{
                    "color" "200 200 150"
                    "visgroupshown" "1"
                    "visgroupautoshown" "1"{VisgroupData}{GroupData}
                    "logicalpos" "[0 0]"
                }}
            }}"""

    writing.finish()
    tools.result(f"{len(Entities)} entities, {len(EntityString)} characters")

    return EntityString


# Runs through the global list of brushes and returns the completed brush-string
def synthesize_brushes():

    BrushString = ""
    writing = tools.progress("Formatting brushes", len(Brushes))
    for index, Brush in enumerate(Brushes):
        key = Brush_Group_Keys[index] if index < len(Brush_Group_Keys) else None
        group_id = Sector_Group_IDs.get(key) if key is not None else None
        BrushString += brush(Brush, group_id)
        writing(index + 1)
    writing.finish()

    tools.result(f"{len(Brushes)} brushes, {len(BrushString)} characters")

    return BrushString


# Runs through the global list of brush-entities and returns the completed VMF string.
def add_faced_brush(x0, x1, y0, y1, z0, z1, faces, visgroup=None, group_key=None):

    # Per-face materials. `faces` keys are top, bottom, nx, px, py, ny.
    # Index 7 is the face dict, 8 is unused, 9 is the visgroup.
    item = [x0, x1, y0, y1, z0, z1, "faces", faces, None]
    if visgroup:
        item.append(visgroup)
    add_brush(item, group_key)


def add_trigger_teleport(
    x0,
    x1,
    y0,
    y1,
    z0,
    z1,
    target,
    visgroup=None,
    spawnflags="1",
    start_disabled="0",
    group_key=None,
):

    Brush_Entites.append(
        {
            "bounds": (x0, x1, y0, y1, z0, z1),
            "classname": "trigger_teleport",
            "target": str(target),
            "spawnflags": str(spawnflags),
            "StartDisabled": str(start_disabled),
            "visgroup": visgroup,
            "group_key": group_key,
        }
    )


def _trigger_teleport_entity(item):

    x0, x1, y0, y1, z0, z1 = item["bounds"]
    solid_brush = [x0, x1, y0, y1, z0, z1, "trigger"]
    if item.get("visgroup"):
        solid_brush += [None, None, item["visgroup"]]
    vis = ""
    if item.get("visgroup"):
        vis = f'\n        "visgroupid" "{resolve_visgroup(item["visgroup"])}"'
    grouped = ""
    if item.get("groupid"):
        grouped = f'\n        "groupid" "{item["groupid"]}"'
    return f"""
entity
{{
    "id" "{get_ID()}"
    "classname" "trigger_teleport"
    "spawnflags" "{item["spawnflags"]}"
    "StartDisabled" "{item["StartDisabled"]}"
    "target" "{item["target"]}"
    {brush(solid_brush)}
    editor
    {{
        "color" "220 30 220"
        "visgroupshown" "1"
        "visgroupautoshown" "1"{vis}{grouped}
    }}
}}"""


def synthesize_brush_entities():

    BrushEntityString = ""
    for Object in Brush_Entites:
        if isinstance(Object, dict):
            BrushEntityString += _trigger_teleport_entity(Object)
        else:
            BrushEntityString += (
                f"""\nentity\n{{\n"id" "{get_ID()}"\n{brush(Object)}}}"""
            )

    tools.note(
        f"Formatted {len(Brush_Entites)} brush-entities into {len(BrushEntityString)} characters."
    )

    return BrushEntityString


# From a set of coordinates and a sector size hint, add the brushe for a floor.
def floor(block_x: int, block_y: int, block_z: int, sector_size: int, group_key=None):
    add_brush(
        [
            block_x,
            (block_x + sector_size),
            block_y,
            (block_y + sector_size),
            block_z,
            (block_z - 16),
            "floor",
        ],
        group_key,
    )


# From a set of coordinates and a sector size hint, add the brush for a ceiling.
def ceiling(block_x: int, block_y: int, block_z: int, sector_size: int, group_key=None):
    add_brush(
        [
            block_x,
            (block_x + sector_size),
            block_y,
            (block_y + sector_size),
            (block_z),
            (block_z + 16),
            "ceiling",
        ],
        group_key,
    )


# From a set of coordinates and a few parameters concerning visclusters specifically, create a brush entity.
def viscluster(
    block_x: int,
    block_y: int,
    floor_z: int,
    ceiling_z: int,
    sector_size: int,
    standoff: int,
):
    add_brush_entity(
        [
            block_x + standoff,
            (block_x + sector_size) - standoff,
            block_y + standoff,
            (block_y + sector_size) - standoff,
            (floor_z - 16) + standoff,
            (ceiling_z + 16) - standoff,
            "viscluster",
        ]
    )


# From coordinates and a listed height and sector size, create a wall brush with the right handedness for the direction
def wall(
    block_x: int,
    block_y: int,
    block_z: int,
    height: int,
    dir: int,
    sector_size: int,
    type="wall",
    group_key=None,
):

    dir = dir % 4

    if dir == 1:
        x_min = sector_size - 16
        x_max = sector_size
        y_min = 0
        y_max = sector_size
    elif dir == 0:
        x_min = 0
        x_max = sector_size
        y_min = sector_size - 16
        y_max = sector_size
    elif dir == 3:
        x_min = 0
        x_max = 16
        y_min = 0
        y_max = sector_size
    elif dir == 2:
        x_min = 0
        x_max = sector_size
        y_min = 0
        y_max = 16

    add_brush(
        [
            block_x + x_min,
            block_x + x_max,
            block_y + y_min,
            block_y + y_max,
            block_z,
            height,
            type,
        ],
        group_key,
    )


def _static_prop(entity):
    # Scatter omits classname; synthesize_entities then writes prop_static.
    if not isinstance(entity, dict):
        return False
    kind = entity.get("classname", "prop_static")
    return kind in (None, False, "", "prop_static")


# get_ID() starts at 1000 and counts solids, sides, and entities.
# Group ids live up here so a cell per sector cannot collide with that counter.
GROUP_ID_BASE = 1000000000

# Fresh-file visgroup ids. A loaded input map does not use these numbers:
# assemble_vmf allocates a new id above that file's max visgroupid for each
# one, and resolve_visgroup() rewrites the literals below on the way out.
# 77 is the light_environment editor id. It used to be written with no
# visgroup block; the Light child under Railmancer is that definition.
VISGROUP_SCATTER = "22"
VISGROUP_NEW_TRACK = "23"
VISGROUP_BLOCKS = "24"
VISGROUP_OLD_TRACK = "25"
VISGROUP_TERRAIN = "26"
VISGROUP_SWITCH_STANDS = "27"
VISGROUP_RAILMANCER = "28"
VISGROUP_ORIGINAL = "29"
VISGROUP_MARKERS = "30"
VISGROUP_LIGHT = "77"
# 30 is the Markers group on the open milepost branch. 31 stays clear of it.
VISGROUP_BUILD_SHEDS = "31"
BUILD_SHEDS_VISGROUP_NAME = "Build Sheds"
# Generated tp3_signal_block and tp3_signal_master. The next import drops
# this group by name so a second run does not adopt the entities.
VISGROUP_SIGNALS = "32"
SIGNALS_VISGROUP_NAME = "Signals"
# One Hammer visgroup for the generated shed shell, the same way Signals
# is its own group. "Build Sheds" stays so an older map still imports
# without adopting its shed track.
VISGROUP_SHEDS = "33"
SHEDS_VISGROUP_NAME = "Sheds"
# Handmade maps already use these names. Trackhammer joins them, and the
# writer reuses an input group with the same name instead of making a second.
VISGROUP_SIGNALED = "34"
SIGNALED_VISGROUP_NAME = "signaled"
VISGROUP_MILEPOST_PATH = "35"
MILEPOST_PATH_VISGROUP_NAME = "milepost path"
# Frogs at every signal-placement candidate. The next signalling run drops
# this group by name so a second pass does not stack a second set.
VISGROUP_SIGNAL_ATTEMPTS = "36"
SIGNAL_ATTEMPTS_VISGROUP_NAME = "Signal Attempts"
_REUSE_VISGROUP_NAMES = (SIGNALED_VISGROUP_NAME, MILEPOST_PATH_VISGROUP_NAME)

# (logical id, Hammer name, parent name or None). Order is the allocation
# order and the order they are written under the parent.
_VISGROUP_SPECS = (
    (VISGROUP_RAILMANCER, "Railmancer", None, "234 131 192"),
    (VISGROUP_SCATTER, "Scatter", "Railmancer", "234 131 192"),
    (VISGROUP_NEW_TRACK, "New Track", "Railmancer", "234 131 192"),
    (VISGROUP_BLOCKS, "Blocks", "Railmancer", "234 131 192"),
    (VISGROUP_TERRAIN, "Terrain", "Railmancer", "234 131 192"),
    (VISGROUP_SWITCH_STANDS, "Switch Stands", "Railmancer", "234 131 192"),
    (VISGROUP_OLD_TRACK, "Old Track", "Railmancer", "234 131 192"),
    (VISGROUP_LIGHT, "Light", "Railmancer", "234 131 192"),
    (VISGROUP_ORIGINAL, "Original", None, "90 140 200"),
    (VISGROUP_BUILD_SHEDS, "Build Sheds", "Railmancer", "196 164 96"),
    (VISGROUP_SHEDS, "Sheds", "Railmancer", "196 164 96"),
    # After Original so a map with no visgroups still gives Original id 9.
    # The writer nests this under Railmancer because of its parent, not its place in the list.
    (VISGROUP_MARKERS, "Markers", "Railmancer", "255 180 40"),
    (VISGROUP_SIGNALS, "Signals", "Railmancer", "220 60 60"),
    (VISGROUP_SIGNALED, "signaled", "Railmancer", "80 180 80"),
    (VISGROUP_MILEPOST_PATH, "milepost path", "Railmancer", "255 180 40"),
    (VISGROUP_SIGNAL_ATTEMPTS, "Signal Attempts", "Railmancer", "80 200 80"),
)

# Sector shells and displacements. Pathfinding cubes pass visgroup 24
# explicitly and stay in Blocks; these have no visgroup of their own.
_TERRAIN_BRUSH_KINDS = ("wall", "floor", "ceiling", "displacement", "viscluster")

# Set by parser.import_track when a VMF is loaded. None means "write a
# fresh file", which is also what an empty import path selects.
base_map = None
# When set, assemble writes a fresh VMF and resolve_visgroup uses these
# ids. The signals and mileposts tools fill this from the input map, then
# drop the base map so the input text is not spliced.
_blank_vis_ids = None
# Which blank visgroup tree to write. None means the signals tree, so a
# signals-only blank file stays the same when this is unset.
_blank_tree = None


class _BaseMap:
    """The input VMF, the track-entity spans to drop, and allocated ids."""

    def __init__(
        self,
        text,
        consumed_spans,
        max_id,
        max_visgroupid,
        visible_light,
        vis_ids,
        reused_visgroups=None,
        kept_spans=None,
    ):
        self.text = text
        self.consumed_spans = consumed_spans
        self.max_id = max_id
        self.max_visgroupid = max_visgroupid
        self.visible_light = visible_light
        self.vis_ids = vis_ids
        self.reused_visgroups = set(reused_visgroups or ())
        # Switch blocks left in the file because their lever already names a stand.
        self.kept_spans = list(kept_spans or ())


def clear_base_map():

    global base_map, _blank_vis_ids, _blank_tree
    base_map = None
    _blank_vis_ids = None
    _blank_tree = None


def resolve_visgroup(stored):

    # Railmancer code stores the fresh-file ids ("22" and so on). With no
    # input those are the real ids. With an input they are rewritten to the
    # ids allocated above that file, so Metaladon's own visgroup 22 is left
    # alone and Scatter does not land on it.
    key = str(stored)
    if _blank_vis_ids is not None:
        return _blank_vis_ids.get(key, key)
    if base_map is None:
        return key
    return base_map.vis_ids.get(key, key)


def _max_quoted_int(text, key):

    numbers = [int(value) for value in re.findall(rf'"{key}"\s+"(\d+)"', text)]
    if not numbers:
        return 0
    return max(numbers)


def _entity_hidden(blocks, index):

    # Wrapper only. Track import uses vmfparse.entity_is_hidden, which also
    # treats visgroupshown 0 and visgroupautoshown 0 as hidden. A
    # light_environment with those flags is still the map's sun, so this
    # check does not use that wider policy.
    from railmancer import vmfparse

    return vmfparse.in_hidden_wrapper(blocks, index)


def _visible_light_environment(text, blocks):

    # "Hidden" here is the hidden { } wrapper. visgroupshown 0 is a
    # different switch: the entity is still the map's sun, so Railmancer
    # must not add a second one.
    for index, block in enumerate(blocks):
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[block.start : block.close_brace + 1]
        match = re.search(r'"classname"\s+"([^"]*)"', body)
        if not match or match.group(1) != "light_environment":
            continue
        if _entity_hidden(blocks, index):
            continue
        return True
    return False


def set_base_map(text, consumed_spans, kept_spans=None):
    """Remember the input file as the document write_to_vmf will extend.

    consumed_spans are (start, end) slices of the entity blocks the parser
    rebuilt. The splicer deletes those and, when a top-level hidden block
    contained nothing else, deletes the wrapper with them.

    kept_spans are switch blocks left in the file because their lever
    already names a stand. Those blocks are not given Original membership,
    so the switch stays as it was written.
    """

    global base_map

    from railmancer import vmfparse

    blocks = vmfparse.parse_blocks(text)
    max_visgroupid = _max_quoted_int(text, "visgroupid")
    vis_ids = {}
    reused_visgroups = set()
    next_vis = max_visgroupid + 1
    for logical, name, _parent, _color in _VISGROUP_SPECS:
        if name in _REUSE_VISGROUP_NAMES:
            existing = vmfparse.visgroup_ids_named(text, name)
            if existing:
                vis_ids[logical] = sorted(existing, key=int)[0]
                reused_visgroups.add(logical)
                continue
        vis_ids[logical] = str(next_vis)
        next_vis += 1

    base_map = _BaseMap(
        text=text,
        consumed_spans=list(consumed_spans),
        max_id=_max_quoted_int(text, "id"),
        max_visgroupid=max_visgroupid,
        visible_light=_visible_light_environment(text, blocks),
        vis_ids=vis_ids,
        reused_visgroups=reused_visgroups,
        kept_spans=kept_spans,
    )


def _visgroup_block(name, vis_id, children="", indent="        ", color="234 131 192"):

    return (
        f"{indent}visgroup\n"
        f"{indent}{{\n"
        f'{indent}    "name" "{name}"\n'
        f'{indent}    "visgroupid" "{vis_id}"\n'
        f'{indent}    "color" "{color}"\n'
        f"{children}"
        f"{indent}}}\n"
    )


def _format_visgroup_tree(id_of, include_original, skip_logical=None):

    # Children are nested inside Railmancer so one checkbox hides everything
    # this run added. Original is a sibling: preserved input objects join it
    # by an extra visgroupid line, and Railmancer's own objects do not.
    skip_logical = skip_logical or set()
    children = ""
    for logical, name, parent, color in _VISGROUP_SPECS:
        if parent != "Railmancer":
            continue
        if logical in skip_logical:
            continue
        children += _visgroup_block(
            name, id_of[logical], indent="            ", color=color
        )
    text = _visgroup_block(
        "Railmancer",
        id_of[VISGROUP_RAILMANCER],
        children=children,
        indent="        ",
    )
    if include_original:
        text += _visgroup_block(
            "Original",
            id_of[VISGROUP_ORIGINAL],
            indent="        ",
            color="90 140 200",
        )
    return text


def _fresh_vis_ids():

    return {logical: logical for logical, _name, _parent, _color in _VISGROUP_SPECS}


def _signals_only_visgroup_tree(id_of):

    # Only the groups the blank file actually uses. Empty Railmancer
    # children would be purged by Hammer on load anyway.
    children = _visgroup_block(
        SIGNALS_VISGROUP_NAME,
        id_of[VISGROUP_SIGNALS],
        indent="            ",
        color="220 60 60",
    )
    if any(
        isinstance(ent, dict)
        and str(ent.get("visgroup") or "") == VISGROUP_SIGNAL_ATTEMPTS
        for ent in get_entities()
    ):
        children += _visgroup_block(
            SIGNAL_ATTEMPTS_VISGROUP_NAME,
            id_of[VISGROUP_SIGNAL_ATTEMPTS],
            indent="            ",
            color="80 200 80",
        )
    return _visgroup_block(
        "Railmancer",
        id_of[VISGROUP_RAILMANCER],
        children=children,
        indent="        ",
    )


def _mileposts_only_visgroup_tree(id_of):

    # Markers holds the collapsed posts, their signs, and the info_null
    # mile markers. Empty Railmancer children would be purged by Hammer.
    children = _visgroup_block(
        "Markers",
        id_of[VISGROUP_MARKERS],
        indent="            ",
        color="255 180 40",
    )
    return _visgroup_block(
        "Railmancer",
        id_of[VISGROUP_RAILMANCER],
        children=children,
        indent="        ",
    )


def _clamp_index(value, count):
    if value < 0:
        return 0
    if value >= count:
        return count - 1
    return value


# (sector id, subsector ix, iy, grouping), or None if the prop stays loose.
# The sector id already separates stacked floors. Subsectors cut x/y.
def scatter_bucket(entity):
    if not _static_prop(entity):
        return None

    from railmancer import cfg, sectors

    grouping = entity.get("grouping")
    pos = entity.get("pos")
    if not grouping or not pos or len(pos) < 3:
        return None
    grouping = str(grouping)

    # Prefer the sector scatter recorded. Fall back to the position lookup.
    sector_id = entity.get("sector_id")
    sector = sectors.get(sector_id) if sector_id else None
    if not sector:
        sector_id = sectors.get_sector_id_at_position(pos)
        sector = sectors.get(sector_id) if sector_id else None
    if not sector:
        return None

    size = cfg.get("sector_real_size")
    n = int(cfg.get("prop_group_subdivisions"))
    if size <= 0:
        return None
    if n < 1:
        n = 1

    sub = size / n
    ix = _clamp_index(math.floor((pos[0] - sector["x"] * size) / sub), n)
    iy = _clamp_index(math.floor((pos[1] - sector["y"] * size) / sub), n)
    return (sector_id, ix, iy, grouping)


def _named_group_keys():

    # Sheds, signal masts, and mileposts. A tuple key is not a sector id,
    # so it does not collide with the sector-group table.
    found = []
    seen = set()

    def add(key):
        if not isinstance(key, tuple) or key in seen:
            return
        seen.add(key)
        found.append(key)

    for key in Brush_Group_Keys:
        add(key)
    for entity in get_entities():
        if isinstance(entity, dict):
            add(entity.get("group_key"))
        elif isinstance(entity, list):
            for item in entity:
                if isinstance(item, dict):
                    add(item.get("group_key"))
    for item in Brush_Entites:
        if isinstance(item, dict):
            add(item.get("group_key"))
    found.sort(key=lambda key: tuple(str(part) for part in key))
    return found


def _assign_named_groups(start_id):

    # One Hammer group per shed, signal mast, and milepost. Brushes look
    # the id up from Sector_Group_IDs; entities carry it as groupid.
    keys = _named_group_keys()
    id_of = {}
    ids = []
    for offset, key in enumerate(keys):
        group_id = str(int(start_id) + offset)
        id_of[key] = group_id
        Sector_Group_IDs[key] = group_id
        ids.append(group_id)

    def stamp(entity):
        if isinstance(entity, dict) and entity.get("group_key") in id_of:
            entity["groupid"] = id_of[entity["group_key"]]
        elif isinstance(entity, list):
            for item in entity:
                stamp(item)

    for entity in get_entities():
        stamp(entity)
    for item in Brush_Entites:
        stamp(item)
    return ids


def _plan_new_ids():
    """Pick the object-id counter and the scatter-group id floor.

    Fresh files keep the old counters: objects from 1001, groups from
    GROUP_ID_BASE. An input file starts objects just above its max "id".
    Groups stay at GROUP_ID_BASE while that range is still above the
    input. If the input already used an id up there, groups take the ids
    immediately above that max and objects continue after the last group,
    so the two counters cannot meet.
    """

    global ID
    entities = get_entities()
    if base_map is None:
        group_ids = assign_scatter_groups(entities, GROUP_ID_BASE)
        sector_ids = _assign_sector_group_ids(GROUP_ID_BASE, len(group_ids))
        named_ids = _assign_named_groups(
            GROUP_ID_BASE + len(group_ids) + len(sector_ids)
        )
        ID = 1000
        return group_ids, sector_ids + named_ids

    if base_map.max_id + 1 >= GROUP_ID_BASE:
        group_base = base_map.max_id + 1
        group_ids = assign_scatter_groups(entities, group_base)
        sector_ids = _assign_sector_group_ids(group_base, len(group_ids))
        named_ids = _assign_named_groups(group_base + len(group_ids) + len(sector_ids))
        # Objects continue after the last group, scatter, sector, and named.
        ID = base_map.max_id + len(group_ids) + len(sector_ids) + len(named_ids)
        return group_ids, sector_ids + named_ids

    group_ids = assign_scatter_groups(entities, GROUP_ID_BASE)
    sector_ids = _assign_sector_group_ids(GROUP_ID_BASE, len(group_ids))
    named_ids = _assign_named_groups(GROUP_ID_BASE + len(group_ids) + len(sector_ids))
    ID = base_map.max_id
    return group_ids, sector_ids + named_ids


def _assign_sector_group_ids(group_base, scatter_count):

    # One group per sector that actually emitted a brush. Sector ids are
    # strings ("3x4x-128"). Tuple keys are named groups, not sectors.
    # Rank is sorted sector id, so the numbers do not depend on compile
    # order. They start after the scatter groups, which keep
    # group_base + 0 .. count-1.
    global Sector_Group_IDs
    keys = sorted({key for key in Brush_Group_Keys if isinstance(key, str)})
    Sector_Group_IDs = {}
    sector_ids = []
    for rank, key in enumerate(keys):
        group_id = str(group_base + scatter_count + rank)
        Sector_Group_IDs[key] = group_id
        sector_ids.append(group_id)
    return sector_ids


# One group per occupied (sector, cell x, cell y, grouping), including a lone prop.
# Id is the group floor plus the key's rank in sorted order, so it does not
# depend on prop order or on how many solids were written.
def assign_scatter_groups(entities, group_base=None):
    if group_base is None:
        group_base = GROUP_ID_BASE

    buckets = {}
    for entity in entities:
        if _static_prop(entity):
            entity.pop("groupid", None)
        key = scatter_bucket(entity)
        if key is None:
            continue
        buckets.setdefault(key, []).append(entity)

    group_ids = []
    for index, key in enumerate(sorted(buckets)):
        group_id = str(group_base + index)
        group_ids.append(group_id)
        for entity in buckets[key]:
            entity["groupid"] = group_id
    return group_ids


def format_prop_groups(group_ids):
    blocks = ""
    for group_id in group_ids:
        blocks += f"""
    group
    {{
        "id" "{group_id}"
        editor
        {{
            "color" "122 179 0"
            "visgroupshown" "1"
            "visgroupautoshown" "1"
        }}
    }}"""
    return blocks


# Assemble the brushes, entities, and brush-entity strings along with header information.
def _merge_spans(spans):

    # Union of the ranges, sorted and disjoint, so a point is covered by
    # at most one of them.
    if not spans:
        return ()
    ordered = sorted(spans)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            if end > prev_end:
                merged[-1] = (prev_start, end)
        else:
            merged.append((start, end))
    return tuple(merged)


def _covered(position, spans):

    # `spans` is the merged form from _merge_spans.
    if not spans:
        return False
    index = bisect.bisect_right(spans, (position, float("inf"))) - 1
    if index < 0:
        return False
    start, end = spans[index]
    return start <= position < end


def _editors_by_parent(blocks):

    # First editor child of each parent, which is what a linear scan found.
    editors = {}
    for block in blocks:
        if (
            block.name == "editor"
            and block.parent is not None
            and block.close_brace >= 0
            and block.parent not in editors
        ):
            editors[block.parent] = block
    return editors


def _block_span(text, block):

    from railmancer import vmfparse

    return vmfparse.line_start(text, block.start), block.close_brace + 1


def _deletion_spans(text, blocks, consumed_spans):
    """Spans to cut out of the input.

    Each consumed track entity is removed. A top-level hidden block whose
    entities are all consumed goes with them, so a rebuilt piece does not
    leave an empty hidden wrapper behind. A hidden block that still holds
    something else keeps the wrapper and loses only the track entity.
    """

    from railmancer import vmfparse

    consumed_entities = set()
    for index, block in enumerate(blocks):
        if block.name != "entity" or block.close_brace < 0:
            continue
        start, end = _block_span(text, block)
        if any(begin <= start and end <= stop for begin, stop in consumed_spans):
            consumed_entities.add(index)

    swallowed = set()
    deletions = []
    for index, block in enumerate(blocks):
        if block.name != "hidden" or block.parent is not None or block.close_brace < 0:
            continue
        entities = [
            child
            for child, child_block in enumerate(blocks)
            if child_block.name == "entity"
            and vmfparse.has_ancestor(blocks, child, {index})
        ]
        if entities and all(child in consumed_entities for child in entities):
            deletions.append(_block_span(text, block))
            swallowed.update(entities)

    for index in sorted(consumed_entities):
        if index in swallowed:
            continue
        deletions.append(_block_span(text, blocks[index]))

    # World solids are not entities, so the loop above never sees them.
    # A span that is exactly one of those solids (build-shed shells, for
    # example) still has to come out. Solids inside an entity leave with
    # that entity and must not be cut a second time.
    entity_indexes = {i for i, block in enumerate(blocks) if block.name == "entity"}
    for index, block in enumerate(blocks):
        if block.name != "solid" or block.close_brace < 0:
            continue
        if vmfparse.has_ancestor(blocks, index, entity_indexes):
            continue
        start, end = _block_span(text, block)
        if any(begin <= start and end <= stop for begin, stop in consumed_spans):
            deletions.append((start, end))
    return deletions


def _original_membership_inserts(text, blocks, deletions, original_id):
    """One extra visgroupid line on every preserved solid and entity.

    Hammer treats repeated visgroupid keys as membership in each group.
    The line is inserted on the editor's closing line, so the rest of
    that object stays as it was, including visgroupshown 0 and any
    hidden { } wrapper around it. An object with no editor gets a small
    one; otherwise it could not join Original.
    """

    from railmancer import vmfparse

    inserts = []
    needle = f'"visgroupid" "{original_id}"'
    editors = _editors_by_parent(blocks)
    covered = _merge_spans(deletions)
    kept = _merge_spans(base_map.kept_spans if base_map is not None else [])
    for index, block in enumerate(blocks):
        if block.name not in ("solid", "entity") or block.close_brace < 0:
            continue
        if _covered(block.start, covered):
            continue
        if kept and _covered(block.start, kept):
            continue

        editor = editors.get(index)
        if editor is not None:
            if _covered(editor.start, covered):
                continue
            body = text[editor.open_brace : editor.close_brace]
            if needle in body:
                continue
            # The key goes on its own line immediately above the editor's
            # closing brace, which stays exactly as it was.
            line_at = vmfparse.line_start(text, editor.close_brace)
            indent = text[line_at : editor.close_brace]
            extra = "\t" if "\t" in indent else "    "
            inserts.append((line_at, f'{indent}{extra}"visgroupid" "{original_id}"\n'))
            continue

        line_at = vmfparse.line_start(text, block.close_brace)
        indent = text[line_at : block.close_brace]
        inner = indent + ("\t" if "\t" in indent else "    ")
        inserts.append(
            (
                line_at,
                (
                    f"{indent}editor\n"
                    f"{indent}{{\n"
                    f'{inner}"visgroupid" "{original_id}"\n'
                    f'{inner}"visgroupshown" "1"\n'
                    f'{inner}"visgroupautoshown" "1"\n'
                    f"{indent}}}\n"
                ),
            )
        )
    return inserts


def _visgroup_insert(text, blocks, tree):

    from railmancer import vmfparse

    visgroups = [
        block
        for block in blocks
        if block.name == "visgroups" and block.parent is None and block.close_brace >= 0
    ]
    if visgroups:
        # In front of the visgroups block's closing line, so every group
        # that was already there is unchanged.
        at = vmfparse.line_start(text, visgroups[0].close_brace)
        return at, tree

    worlds = [
        block
        for block in blocks
        if block.name == "world" and block.parent is None and block.close_brace >= 0
    ]
    if not worlds:
        raise ValueError("The input VMF has no top-level world block.")
    at = vmfparse.line_start(text, worlds[0].start)
    return at, "visgroups\n{\n" + tree + "}\n"


def _line_after(text, position):

    # The first character of the line after the one that holds position.
    # Inserting on the closing line itself would land inside that block:
    # line_start of the character after "}" is still the "}" line, because
    # that character is the newline that ends it.
    newline = text.find("\n", position)
    if newline < 0:
        return len(text)
    return newline + 1


def _world_and_entity_insert_points(text, blocks):
    """Where new world contents and new entities are spliced.

    World contents go in front of the world's closing line, which is
    where this writer already puts solids and group blocks. Entities go
    on the line after the last top-level entity or hidden-entity block,
    which is in front of cameras and cordons and outside that block.
    """

    from railmancer import vmfparse

    worlds = [
        block
        for block in blocks
        if block.name == "world" and block.parent is None and block.close_brace >= 0
    ]
    if len(worlds) != 1:
        raise ValueError(
            f"Expected exactly one top-level world block, found {len(worlds)}."
        )
    world = worlds[0]
    entries = []
    for index, block in enumerate(blocks):
        if block.close_brace < 0:
            continue
        if block.name == "entity" and block.parent is None:
            entries.append(block)
            continue
        if block.name != "hidden" or block.parent is not None:
            continue
        contains_entity = any(
            child.name == "entity"
            and vmfparse.has_ancestor(blocks, child_index, {index})
            for child_index, child in enumerate(blocks)
        )
        if contains_entity:
            entries.append(block)

    if entries:
        last = max(entries, key=lambda block: block.close_brace)
        entity_at = _line_after(text, last.close_brace)
    else:
        entity_at = _line_after(text, world.close_brace)

    world_at = vmfparse.line_start(text, world.close_brace)
    return world_at, entity_at


def _apply_edits(text, deletions, insertions):

    # Drop an insert that would have landed inside a block we are deleting
    # (the editor of a consumed track entity). Edits are applied from the
    # end, so an earlier index still refers to the original string. The
    # pieces are collected and joined once instead of copying the whole
    # text for every edit. Equal positions keep the old order: deletions
    # were listed first, and the stable reverse sort leaves them ahead of
    # an insert at the same index, which means the insert is applied second
    # and therefore ends up in front of whatever the deletion left.
    covered = _merge_spans(deletions)
    insertions = [
        (pos, chunk)
        for pos, chunk in insertions
        if chunk and not _covered(pos, covered)
    ]
    operations = [("del", start, end, "") for start, end in deletions]
    operations.extend(("ins", pos, pos, chunk) for pos, chunk in insertions)
    operations.sort(key=lambda item: item[1], reverse=True)

    pieces = []
    cursor = len(text)
    for kind, start, end, chunk in operations:
        if end < cursor:
            pieces.append(text[end:cursor])
        if kind == "ins":
            pieces.append(chunk)
        cursor = start
    if cursor:
        pieces.append(text[:cursor])
    pieces.reverse()
    return "".join(pieces)


def _splice_base(brush_string, group_string, entity_string):

    from railmancer import vmfparse

    if base_map == None:
        return ""

    text = base_map.text
    blocks = vmfparse.parse_blocks(text)
    deletions = _deletion_spans(text, blocks, base_map.consumed_spans)
    insertions = _original_membership_inserts(
        text, blocks, deletions, base_map.vis_ids[VISGROUP_ORIGINAL]
    )
    insertions.append(
        _visgroup_insert(
            text,
            blocks,
            _format_visgroup_tree(
                base_map.vis_ids,
                include_original=True,
                skip_logical=base_map.reused_visgroups,
            ),
        )
    )

    world_at, entity_at = _world_and_entity_insert_points(text, blocks)
    world_chunk = brush_string + group_string
    if world_chunk and not world_chunk.endswith("\n"):
        world_chunk += "\n"
    if world_chunk:
        insertions.append((world_at, world_chunk))

    if entity_string and not entity_string.endswith("\n"):
        entity_string += "\n"
    if entity_string:
        insertions.append((entity_at, entity_string))

    return _apply_edits(text, deletions, insertions)


def _signal_entity(ent):
    """True for a generated signal, block, mast, bracket, or attempt frog."""

    if not isinstance(ent, dict):
        return False
    kind = ent.get("classname")
    if kind in ("tp3_signal_block", "tp3_signal_master", "tp3_signal_slave"):
        return True
    vis = str(ent.get("visgroup") or "")
    if vis == VISGROUP_SIGNALS:
        return True
    mdl = str(ent.get("mdl") or "")
    return vis == VISGROUP_SIGNAL_ATTEMPTS and "frog.mdl" in mdl


def _paste_visgroup_id(text, name, next_id):
    """Reuse the input's id for this visgroup name, or take the next free id."""

    from railmancer import vmfparse

    existing = vmfparse.visgroup_ids_named(text, name) if text else set()
    if existing:
        return sorted(existing, key=int)[0], next_id
    chosen = str(next_id)
    return chosen, next_id + 1


def _milepost_entity(ent):
    """True for a collapsed milepost, its signs, or an info_null mile marker."""

    if not isinstance(ent, dict):
        return False
    vis = str(ent.get("visgroup") or "")
    if vis == VISGROUP_MARKERS:
        return True
    kind = ent.get("classname")
    name = str(ent.get("targetname") or "")
    if kind == "info_null" and name.startswith("mp_"):
        return True
    if kind == "tp3_sign_world":
        return True
    return name.startswith("post_")


def prepare_blank_signal_vmf():
    """Keep the generated signals and write them as a fresh VMF.

    Signalling has already read the input's ``signaled`` and
    ``interlocking`` visgroups. Imported track stays out of the blank
    file. Visgroup ids match the input when that map already has
    ``Signals`` or ``Signal Attempts``; otherwise they sit above the
    input's highest visgroup id so a paste does not land on another group.
    """

    global _blank_vis_ids, _blank_tree, base_map

    text = base_map.text if base_map is not None else ""
    next_id = (base_map.max_visgroupid + 1) if base_map is not None else 1
    ids = _fresh_vis_ids()
    rail_id, next_id = _paste_visgroup_id(text, "Railmancer", next_id)
    signals_id, next_id = _paste_visgroup_id(text, SIGNALS_VISGROUP_NAME, next_id)
    attempts_id, next_id = _paste_visgroup_id(
        text, SIGNAL_ATTEMPTS_VISGROUP_NAME, next_id
    )
    ids[VISGROUP_RAILMANCER] = rail_id
    ids[VISGROUP_SIGNALS] = signals_id
    ids[VISGROUP_SIGNAL_ATTEMPTS] = attempts_id

    kept = [ent for ent in get_entities() if _signal_entity(ent)]
    Entities[:] = kept
    Brushes.clear()
    Brush_Group_Keys.clear()
    Brush_Entites.clear()
    Sector_Group_IDs.clear()
    _blank_vis_ids = ids
    _blank_tree = _signals_only_visgroup_tree
    # Drop the input document so the write is a fresh file. The ids above
    # stay until the next clear_base_map.
    base_map = None


def prepare_blank_milepost_vmf():
    """Keep the finished mileposts and write them as a fresh VMF.

    Placement and the stand collapse have already run. Track stays out of
    the blank file. Visgroup ids match the input when that map already has
    ``Markers``; otherwise they sit above the input's highest visgroup id
    so a paste does not land on another group.
    """

    global _blank_vis_ids, _blank_tree, base_map

    text = base_map.text if base_map is not None else ""
    next_id = (base_map.max_visgroupid + 1) if base_map is not None else 1
    ids = _fresh_vis_ids()
    rail_id, next_id = _paste_visgroup_id(text, "Railmancer", next_id)
    markers_id, next_id = _paste_visgroup_id(text, "Markers", next_id)
    ids[VISGROUP_RAILMANCER] = rail_id
    ids[VISGROUP_MARKERS] = markers_id

    kept = [ent for ent in get_entities() if _milepost_entity(ent)]
    Entities[:] = kept
    Brushes.clear()
    Brush_Group_Keys.clear()
    Brush_Entites.clear()
    Sector_Group_IDs.clear()
    _blank_vis_ids = ids
    _blank_tree = _mileposts_only_visgroup_tree
    # Drop the input document so the write is a fresh file. The ids above
    # stay until the next clear_base_map.
    base_map = None


def assemble_vmf():

    with tools.stage("Allocating ids"):
        group_ids, sector_ids = _plan_new_ids()
    with tools.stage("Formatting"):
        BrushString = synthesize_brushes()
        GroupString = format_prop_groups(group_ids + sector_ids)
        EntityString = synthesize_entities(get_entities())
        BrushEntityString = synthesize_brush_entities()
        new_entities = EntityString + BrushEntityString

        if base_map is None:
            fresh = _fresh_vmf(BrushString, GroupString, new_entities)

    if base_map is not None:
        with tools.stage("Splicing"):
            return _splice_base(BrushString, GroupString, new_entities)
    return fresh


def _fresh_vmf(BrushString, GroupString, new_entities):

    Start = """versioninfo
    {
        "editorversion" "400"
        "editorbuild" "8868"
        "mapversion" "4"
        "formatversion" "100"
        "prefab" "0"
    }
    visgroups
    {
__VISGROUPS__    }
    viewsettings
    {
        "bSnapToGrid" "1"
        "bShowGrid" "1"
        "bShowLogicalGrid" "0"
        "nGridSpacing" "32"
    }
    palette_plus
    {
        "color0" "255 255 255"
        "color1" "255 255 255"
        "color2" "255 255 255"
        "color3" "255 255 255"
        "color4" "255 255 255"
        "color5" "255 255 255"
        "color6" "255 255 255"
        "color7" "255 255 255"
        "color8" "255 255 255"
        "color9" "255 255 255"
        "color10" "255 255 255"
        "color11" "255 255 255"
        "color12" "255 255 255"
        "color13" "255 255 255"
        "color14" "255 255 255"
        "color15" "255 255 255"
    }
    colorcorrection_plus
    {
        "name0" ""
        "weight0" "1"
        "name1" ""
        "weight1" "1"
        "name2" ""
        "weight2" "1"
        "name3" ""
        "weight3" "1"
    }
    light_plus
    {
        "samples_sun" "6"
        "samples_ambient" "40"
        "samples_vis" "256"
        "texlight" ""
        "incremental_delay" "0"
        "bake_dist" "1024"
        "radius_scale" "1"
        "brightness_scale" "1"
        "ao_scale" "0"
        "bounced" "1"
        "incremental" "1"
        "supersample" "0"
        "bleed_hack" "1"
        "soften_cosine" "0"
        "debug" "0"
        "cubemap" "1"
    }
    postprocess_plus
    {
        "enable" "1"
        "copied_from_controller" "1"
        "bloom_scale" "1"
        "bloom_exponent" "2.5"
        "bloom_saturation" "1"
        "auto_exposure_min" "0.5"
        "auto_exposure_max" "2"
        "tonemap_percent_target" "60"
        "tonemap_percent_bright_pixels" "2"
        "tonemap_min_avg_luminance" "3"
        "tonemap_rate" "1"
        "vignette_enable" "0"
        "vignette_start" "1"
        "vignette_end" "2"
        "vignette_blur" "0"
    }
    bgimages_plus
    {
    }
    world
    {
        "id" "1"
        "mapversion" "4"
        "classname" "worldspawn"
        "detailmaterial" "detail/detailsprites"
        "detailvbsp" "detail.vbsp"
        "maxpropscreenwidth" "-1"
        "skyname" "sky_stormfront_01"
        """

    End = """
    cameras
    {
        "activecamera" "-1"
    }
    cordons
    {
        "active" "0"
    }"""

    if _blank_vis_ids is not None:
        tree = _blank_tree or _signals_only_visgroup_tree
        vis_tree = tree(_blank_vis_ids)
    else:
        vis_tree = _format_visgroup_tree(_fresh_vis_ids(), include_original=False)
    Start = Start.replace(
        "__VISGROUPS__",
        vis_tree,
    )

    return Start + BrushString + GroupString + "}" + new_entities + End


# Save the assembled VMF. Group blocks sit inside world, after the solids.
def write_to_vmf(filename):

    with tools.stage("Assembling the VMF"):
        content = assemble_vmf()

    directory = settings.get("vmf_output_dir")
    full_file_path = os.path.join(directory, filename)

    with tools.stage("Writing the file"):
        try:
            os.makedirs(directory, exist_ok=True)

            with open(full_file_path, "w", encoding="utf-8") as file:
                file.write(content)
            tools.note(f"File saved successfully: {full_file_path}")
            return True
        except Exception as exc:
            # The map is already built. Say so, and do not raise.
            tools.warning(f"VMF WRITE FAILED: {full_file_path}")
            tools.warning(str(exc))
            tools.warning("The map was built. The file was not saved.")
            try:
                sys.stderr.write(
                    f"VMF WRITE FAILED: {full_file_path}\n"
                    f"{exc}\n"
                    "The map was built. The file was not saved.\n"
                )
                sys.stderr.flush()
            except Exception:
                pass
            return False


# Convert a "raw" displacement + alpha and heights (presampled) into a properly compiled grid of data ready to be inserted into a displacement-brush string
def data_to_dispinfo(raw_displacement, heights, alphas, offsets=None):

    def row_encode(grid, vectors=False):

        rot = [list(row) for row in zip(*grid)][::-1]

        String = ""
        for x in range(9):
            Row = ""
            for entry in rot[x]:
                if vectors:
                    for part in entry:
                        Row += str(round(part, 3)) + " "
                else:
                    Row += str(round(entry, 3)) + " "

            Row.strip()

            String += '\n    				"row' + str(x) + '" "' + Row + '"'

        return String

    if offsets is None:
        offsets = [[(0.0, 0.0, 0.0) for _ in range(9)] for _ in range(9)]

    X_Start, X_End, Y_Start, Y_End, Z_Start, Z_End = raw_displacement[:6]

    return f"""			dispinfo
			{{
				"power" "3"
				"startposition" "[{min(X_Start,X_End)} {min(Y_Start,Y_End)} {0}]"
				"flags" "0"
				"elevation" "0"
				"subdiv" "0"
				normals
				{{
					"row0" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row1" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row2" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row3" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row4" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row5" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row6" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row7" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row8" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
				}}
				distances
				{{{row_encode(heights)}
				}}
				offsets
				{{{row_encode(offsets, vectors=True)}
				}}
				offset_normals
				{{
					"row0" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row1" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row2" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row3" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row4" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row5" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row6" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row7" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
					"row8" "0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1 0 0 1"
				}}
				alphas
				{{{row_encode(alphas)}
				}}
				triangle_tags
				{{
					"row0" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row1" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row2" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row3" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row4" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row5" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row6" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
					"row7" "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"
				}}
				allowed_verts
				{{
					"10" "-1 -1 -1 -1 -1 -1 -1 -1 -1 -1"
				}}
			}}"""


# Places a frog entity at the supplied location (and rotation if requested)
def frog(pos, ang=[0, 0, 0], visgroup=None):

    ent = blank_entity(pos, "models/props_2fort/frog.mdl", ang)
    if visgroup:
        ent["visgroup"] = visgroup
    add_entity(ent)


# Visibility function for other systems to see all the current entities.
def get_entities():

    return Entities
