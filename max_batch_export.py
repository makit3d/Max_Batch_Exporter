r"""
Max Batch Exporter
==================
Batch FBX export for 3ds Max: copies each selected object, moves it to
the world origin by its pivot, exports to a per-object FBX file, then
deletes the temporary copy. Original scene is left untouched.

Workflow:
    1. Either select objects in Max before running, or use "Choose from
       scene" to make the selection from the dialog.
    2. Pick an output folder.
    3. Adjust FBX options and filename rules.
    4. Click Export. Each selected object is exported to its own .fbx.

Filename rule:
    Object name has its trailing "_NNN" stripped (e.g.
    "e1u1Rm1_Wall2M_022" -> "e1u1Rm1_Wall2M.fbx"). Only the LAST
    _NNN at the end of the name is removed. Names that don't end
    in _NNN are left alone. If the result is empty, the object is
    skipped with a warning.

Usage:
    From the 3ds Max Scripting Listener (Python tab), run:
        import sys
        sys.path.append(r"C:\path\to\folder\containing\this\file")
        import max_batch_export
        max_batch_export.show_ui()

Author: Richard / MakIt3D
License: TBD (private development; will be MIT/GPL on community release)
Version: 0.2.1
"""

import os
import re
import time
import traceback
from pymxs import runtime as rt

from PySide2 import QtCore, QtGui, QtWidgets


# ---------------------------------------------------------------------------
# Filename rules
# ---------------------------------------------------------------------------

# Strip the LAST "_NNN" from a name (underscore followed by digits at end).
# "e1u1Rm1_Wall2M_022" -> "e1u1Rm1_Wall2M"
# "Wall2M_022_017"     -> "Wall2M_022"  (only LAST suffix)
# "Wall2M"             -> "Wall2M"      (no change)
SUFFIX_PATTERN = re.compile(r'_\d+$')

# Characters not safe in Windows filenames — replaced with underscore.
ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def strip_suffix(name):
    """Remove a trailing _NNN sequence from the name. Returns the stripped
    name, or the original if no such suffix exists. May return empty if
    the name was entirely a _NNN suffix (caller must handle that)."""
    return SUFFIX_PATTERN.sub('', name)


def sanitize_filename(name):
    """Replace characters that are illegal in Windows filenames with '_'.
    Does not lowercase or otherwise alter case."""
    return ILLEGAL_FILENAME_CHARS.sub('_', name)


# ---------------------------------------------------------------------------
# Dark theme palette — matches the BSP Importer for visual consistency
# ---------------------------------------------------------------------------

DARK_STYLESHEET = """
QDialog, QWidget {
    background-color: #2D2D30;
    color: #DCDCDC;
}
QGroupBox {
    background-color: #2D2D30;
    border: 1px solid #505054;
    border-radius: 3px;
    margin-top: 12px;
    padding-top: 8px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 6px;
    color: #A0A0A0;
}
QLabel { background: transparent; color: #DCDCDC; }
QLineEdit, QPlainTextEdit, QTextEdit {
    background-color: #1E1E20;
    color: #DCDCDC;
    border: 1px solid #505054;
    border-radius: 2px;
    padding: 3px;
    selection-background-color: #007ACC;
}
QLineEdit:read-only { color: #B0B0B0; }
QPushButton {
    background-color: #3C3C40;
    color: #DCDCDC;
    border: 1px solid #505054;
    border-radius: 2px;
    padding: 5px 14px;
    min-width: 70px;
}
QPushButton:hover { background-color: #4A4A4F; border: 1px solid #707074; }
QPushButton:pressed { background-color: #2A2A2D; }
QPushButton:disabled {
    background-color: #2A2A2D; color: #707070; border: 1px solid #404044;
}
QPushButton#accentButton {
    background-color: #007ACC; color: white;
    border: 1px solid #1A8AD4; font-weight: bold;
}
QPushButton#accentButton:hover { background-color: #1A8AD4; }
QPushButton#accentButton:pressed { background-color: #006AB4; }
QPushButton#accentButton:disabled {
    background-color: #2A4458; color: #808080; border: 1px solid #2A4458;
}
QCheckBox { background: transparent; color: #DCDCDC; spacing: 6px; }
QCheckBox::indicator {
    width: 14px; height: 14px;
    border: 1px solid #707074;
    background-color: #1E1E20;
    border-radius: 2px;
}
QCheckBox::indicator:checked {
    background-color: #007ACC; border: 1px solid #1A8AD4;
}
QCheckBox::indicator:hover { border: 1px solid #909094; }
QRadioButton { background: transparent; color: #DCDCDC; spacing: 6px; }
QRadioButton::indicator {
    width: 14px; height: 14px;
    border: 1px solid #707074;
    background-color: #1E1E20;
    border-radius: 7px;
}
QRadioButton::indicator:checked {
    background-color: #007ACC; border: 1px solid #1A8AD4;
}
QScrollBar:vertical {
    background: #2D2D30; width: 12px; border: none;
}
QScrollBar::handle:vertical {
    background: #505054; min-height: 20px; border-radius: 2px;
}
QScrollBar::handle:vertical:hover { background: #707074; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def _max_main_window():
    """Find Max's main window among Qt's top-level widgets. Same approach
    as the BSP Importer — avoids the wrapInstance-on-HWND crash."""
    app = QtWidgets.QApplication.instance()
    if app is None:
        return None
    try:
        for w in app.topLevelWidgets():
            if isinstance(w, QtWidgets.QMainWindow):
                title = w.windowTitle() or ""
                if "Autodesk" in title or "3ds Max" in title or w.parent() is None:
                    return w
    except Exception:
        pass
    try:
        return app.activeWindow()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Collision-resolution popup with "apply to all" support
# ---------------------------------------------------------------------------

class CollisionDialog(QtWidgets.QDialog):
    """
    Popup shown when an output file already exists. Three outcomes:
      - Overwrite: write the new file over the existing one
      - Skip: leave the existing file alone, skip this export
      - (with apply_to_all checked): use the chosen action for all
        remaining collisions in this batch without asking again
    """

    OVERWRITE = "overwrite"
    SKIP = "skip"

    def __init__(self, filename, parent=None):
        super(CollisionDialog, self).__init__(parent)
        self.setStyleSheet(DARK_STYLESHEET)
        self.setWindowTitle("File already exists")
        self.setMinimumWidth(420)

        self._result = self.SKIP
        self._apply_to_all = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        msg = QtWidgets.QLabel(
            "The file <b>{}</b> already exists.<br><br>"
            "Overwrite the existing file, or skip this export?".format(
                filename))
        msg.setWordWrap(True)
        layout.addWidget(msg)

        self._chk_apply_all = QtWidgets.QCheckBox(
            "Apply this choice to all remaining collisions")
        self._chk_apply_all.setChecked(True)  # default to bulk handling
        layout.addWidget(self._chk_apply_all)

        layout.addStretch(1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)

        skip_btn = QtWidgets.QPushButton("Skip")
        skip_btn.clicked.connect(self._on_skip)
        btn_row.addWidget(skip_btn)

        over_btn = QtWidgets.QPushButton("Overwrite")
        over_btn.setObjectName("accentButton")
        over_btn.clicked.connect(self._on_overwrite)
        btn_row.addWidget(over_btn)

        layout.addLayout(btn_row)

    def _on_skip(self):
        self._result = self.SKIP
        self._apply_to_all = self._chk_apply_all.isChecked()
        self.accept()

    def _on_overwrite(self):
        self._result = self.OVERWRITE
        self._apply_to_all = self._chk_apply_all.isChecked()
        self.accept()

    @property
    def chosen_action(self):
        return self._result

    @property
    def apply_to_all(self):
        return self._apply_to_all


# ---------------------------------------------------------------------------
# FBX exporter wrapper
# ---------------------------------------------------------------------------

def configure_fbx_settings(options):
    """
    Apply FBX exporter settings via the FBXExporterSetParam MAXScript
    function. Settings are global state on Max's FBX exporter — they
    persist across calls within a session.

    options dict keys:
      Geometry:
        smoothing_groups   (bool) - per-face smoothing data
        turbosmooth        (bool) - collapse TurboSmooth before export
        preserve_instances (bool) - keep instanced geometry shared
        selection_sets     (bool) - export named selection sets
        convert_dummies    (bool) - deforming dummies become bones
        triangulate        (bool) - n-gons -> triangles at export
        preserve_edge_orientation (bool) - explicit triangulation edges

      Include:
        cameras            (bool)
        lights             (bool)

      Units:
        units_automatic    (bool) - auto-convert from scene units
        scene_units        (str)  - 'mm','cm','m','in','ft' (used when
                                    units_automatic is False)

      Axis:
        up_axis            (str)  - 'Z' or 'Y'

      Media / format:
        embed_media        (bool) - bake textures into the FBX
        ascii_format       (bool) - text format (otherwise binary)

    Param names below come from Autodesk's FBX Exporter MAXScript
    reference; see "FBX File Export Properties" in the Max SDK docs.
    """
    setp = rt.FBXExporterSetParam

    # ---- Geometry ----
    setp("SmoothingGroups", bool(options.get('smoothing_groups', True)))
    # The 'TurboSmooth' checkbox in the GUI maps to the SmoothMeshExport
    # parameter in MAXScript — one of the FBX exporter's weirder naming
    # inconsistencies.
    setp("SmoothMeshExport", bool(options.get('turbosmooth', False)))
    setp("Preserveinstances", bool(options.get('preserve_instances', True)))
    # The bool toggle for selection set export is SelectionSetExport.
    # 'SelectionSet' (without Export suffix) is a separate parameter
    # that takes a STRING (the name of a specific set to export) —
    # passing False to that produces the cryptic
    # "Unable to convert: false to type: String" error.
    setp("SelectionSetExport", bool(options.get('selection_sets', False)))
    # 'Convert Deforming Dummies to Bones' in the GUI maps to GeomAsBone.
    setp("GeomAsBone", bool(options.get('convert_dummies', True)))
    setp("Triangulate", bool(options.get('triangulate', False)))
    setp("PreserveEdgeOrientation",
         bool(options.get('preserve_edge_orientation', True)))

    # ---- Include ----
    setp("Cameras", bool(options.get('cameras', True)))
    setp("Lights", bool(options.get('lights', True)))

    # ---- Animation (kept from v0.1; off by default for static assets) ----
    setp("Animation", bool(options.get('animation', False)))

    # ---- Units ----
    # The FBX exporter doesn't actually have an "Automatic" toggle. The
    # GUI's Automatic checkbox just controls whether we explicitly set a
    # unit conversion — when on, we leave ConvertUnit alone so the scene's
    # current unit setting is used as-is. When off, we set ConvertUnit
    # explicitly so the FBX is converted to the chosen unit on export.
    units_auto = bool(options.get('units_automatic', True))
    if not units_auto:
        # Map our short codes to FBX's expected strings
        unit_map = {
            'mm': "mm",
            'cm': "cm",
            'm':  "m",
            'in': "in",
            'ft': "ft",
        }
        chosen = unit_map.get(options.get('scene_units', 'cm'), "cm")
        setp("ConvertUnit", chosen)

    # ---- Axis ----
    setp("UpAxis", options.get('up_axis', 'Z'))

    # ---- Media ----
    setp("EmbedTextures", bool(options.get('embed_media', True)))

    # ---- Format ----
    setp("ASCII", bool(options.get('ascii_format', False)))

    # FBX version — 2014/2015 is widely compatible with engines
    try:
        setp("FileVersion", "FBX201400")
    except Exception:
        pass


def export_one_fbx(obj, out_path):
    """
    Export a single Max node to FBX at the given path. The node must
    already be positioned/configured the way it should appear in the
    exported file.

    Returns True on success, False on failure.
    """
    # Select only this object — exportFile with selectedOnly:true uses
    # the current selection as the export set.
    rt.select(obj)
    try:
        rt.exportFile(out_path, rt.Name('noPrompt'), selectedOnly=True,
                      using=rt.FBXEXP)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Main dialog
# ---------------------------------------------------------------------------

# Module-level reference to keep the dialog alive after show_ui() returns.
_dialog_instance = None


class BatchExportDialog(QtWidgets.QDialog):
    """
    Main batch export dialog. Provides selection-source choice, output
    folder picker, FBX options, suffix-stripping rule, log, and Export
    button.
    """

    # Selection source modes
    MODE_CURRENT = "current"          # use whatever's selected in Max now
    MODE_FROM_SCENE = "from_scene"    # user makes selection in Max, dialog
                                       # confirms before exporting

    def __init__(self, parent=None):
        super(BatchExportDialog, self).__init__(parent)
        self.setWindowTitle("Max Batch Exporter  v0.2.1")
        self.setStyleSheet(DARK_STYLESHEET)
        self.resize(700, 900)
        self.setMinimumSize(620, 740)

        self._output_dir = None

        self._build_ui()
        self._refresh_selection_banner()

    # -- UI construction ----------------------------------------------------

    def _build_ui(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        # Header
        header = QtWidgets.QLabel("Max Batch Exporter")
        hf = header.font()
        hf.setPointSize(hf.pointSize() + 4)
        hf.setBold(True)
        header.setFont(hf)
        outer.addWidget(header)

        sub = QtWidgets.QLabel(
            "Batch FBX export with per-object pivot-to-origin")
        sub.setStyleSheet("color: #A0A0A0;")
        outer.addWidget(sub)

        # ---- Selection source group ----
        sel_group = QtWidgets.QGroupBox("Selection source")
        sg_layout = QtWidgets.QVBoxLayout(sel_group)
        sg_layout.setContentsMargins(10, 14, 10, 10)
        sg_layout.setSpacing(6)

        # Banner showing current selection state — updated on Refresh
        self._sel_banner = QtWidgets.QLabel("(checking selection...)")
        self._sel_banner.setWordWrap(True)
        self._sel_banner.setStyleSheet(
            "padding: 6px; background-color: #1E1E20; "
            "border: 1px solid #505054; border-radius: 2px;")
        sg_layout.addWidget(self._sel_banner)

        # Buttons row
        sel_btn_row = QtWidgets.QHBoxLayout()
        sel_btn_row.setSpacing(6)

        refresh_btn = QtWidgets.QPushButton("Refresh selection")
        refresh_btn.clicked.connect(self._refresh_selection_banner)
        sel_btn_row.addWidget(refresh_btn)

        from_scene_btn = QtWidgets.QPushButton("Choose from scene...")
        from_scene_btn.clicked.connect(self._on_choose_from_scene)
        sel_btn_row.addWidget(from_scene_btn)

        sel_btn_row.addStretch(1)
        sg_layout.addLayout(sel_btn_row)

        outer.addWidget(sel_group)

        # ---- Output folder group ----
        out_group = QtWidgets.QGroupBox("Output folder")
        og_layout = QtWidgets.QHBoxLayout(out_group)
        og_layout.setContentsMargins(10, 14, 10, 10)
        og_layout.setSpacing(6)

        self._out_edit = QtWidgets.QLineEdit()
        self._out_edit.setReadOnly(True)
        self._out_edit.setPlaceholderText(
            "Click Browse to choose where the FBX files go")
        og_layout.addWidget(self._out_edit, 1)

        out_browse_btn = QtWidgets.QPushButton("Browse...")
        out_browse_btn.clicked.connect(self._on_browse_output)
        og_layout.addWidget(out_browse_btn)

        outer.addWidget(out_group)

        # ---- Naming group ----
        name_group = QtWidgets.QGroupBox("Filename rule")
        ng_layout = QtWidgets.QVBoxLayout(name_group)
        ng_layout.setContentsMargins(10, 14, 10, 10)
        ng_layout.setSpacing(6)

        self._chk_strip_suffix = QtWidgets.QCheckBox(
            "Strip trailing '_NNN' from object name")
        self._chk_strip_suffix.setChecked(True)
        self._chk_strip_suffix.stateChanged.connect(self._update_naming_hint)
        ng_layout.addWidget(self._chk_strip_suffix)

        self._naming_hint = QtWidgets.QLabel("")
        self._naming_hint.setStyleSheet("color: #A0A0A0;")
        self._naming_hint.setWordWrap(True)
        ng_layout.addWidget(self._naming_hint)
        self._update_naming_hint()

        outer.addWidget(name_group)

        # ---- FBX options group ----
        # Organized into subsections (Geometry / Include / Units / Axis /
        # Media+Format) using nested QGroupBoxes for visual grouping.
        fbx_group = QtWidgets.QGroupBox("FBX options")
        fg_outer = QtWidgets.QVBoxLayout(fbx_group)
        fg_outer.setContentsMargins(10, 14, 10, 10)
        fg_outer.setSpacing(8)

        # ---- Geometry subsection ----
        geo_box = QtWidgets.QGroupBox("Geometry")
        geo_grid = QtWidgets.QGridLayout(geo_box)
        geo_grid.setContentsMargins(10, 14, 10, 8)
        geo_grid.setHorizontalSpacing(20)
        geo_grid.setVerticalSpacing(4)

        self._chk_smoothing = QtWidgets.QCheckBox("Smoothing groups")
        self._chk_smoothing.setChecked(True)
        geo_grid.addWidget(self._chk_smoothing, 0, 0)

        self._chk_turbosmooth = QtWidgets.QCheckBox("Turbosmooth")
        self._chk_turbosmooth.setChecked(False)
        geo_grid.addWidget(self._chk_turbosmooth, 0, 1)

        self._chk_preserve_instances = QtWidgets.QCheckBox(
            "Preserve instances")
        self._chk_preserve_instances.setChecked(True)
        geo_grid.addWidget(self._chk_preserve_instances, 1, 0)

        self._chk_selection_sets = QtWidgets.QCheckBox("Selection sets")
        self._chk_selection_sets.setChecked(False)
        geo_grid.addWidget(self._chk_selection_sets, 1, 1)

        self._chk_convert_dummies = QtWidgets.QCheckBox(
            "Convert deforming dummies to bones")
        self._chk_convert_dummies.setChecked(True)
        geo_grid.addWidget(self._chk_convert_dummies, 2, 0, 1, 2)

        self._chk_triangulate = QtWidgets.QCheckBox("Triangulate")
        self._chk_triangulate.setChecked(False)
        geo_grid.addWidget(self._chk_triangulate, 3, 0)

        self._chk_preserve_edge_orientation = QtWidgets.QCheckBox(
            "Preserve edge orientation")
        self._chk_preserve_edge_orientation.setChecked(True)
        geo_grid.addWidget(self._chk_preserve_edge_orientation, 3, 1)

        fg_outer.addWidget(geo_box)

        # ---- Include subsection (Cameras / Lights) ----
        inc_box = QtWidgets.QGroupBox("Include")
        inc_row = QtWidgets.QHBoxLayout(inc_box)
        inc_row.setContentsMargins(10, 14, 10, 8)
        inc_row.setSpacing(20)

        self._chk_cameras = QtWidgets.QCheckBox("Cameras")
        self._chk_cameras.setChecked(True)
        inc_row.addWidget(self._chk_cameras)

        self._chk_lights = QtWidgets.QCheckBox("Lights")
        self._chk_lights.setChecked(True)
        inc_row.addWidget(self._chk_lights)

        inc_row.addStretch(1)
        fg_outer.addWidget(inc_box)

        # ---- Units subsection ----
        units_box = QtWidgets.QGroupBox("Units")
        units_row = QtWidgets.QHBoxLayout(units_box)
        units_row.setContentsMargins(10, 14, 10, 8)
        units_row.setSpacing(10)

        self._chk_units_auto = QtWidgets.QCheckBox("Automatic")
        self._chk_units_auto.setChecked(True)
        self._chk_units_auto.stateChanged.connect(self._update_units_enabled)
        units_row.addWidget(self._chk_units_auto)

        units_lbl = QtWidgets.QLabel("Scene units:")
        units_row.addWidget(units_lbl)

        self._units_combo = QtWidgets.QComboBox()
        # (display_name, internal_code) - internal code matches our
        # configure_fbx_settings unit_map keys
        self._unit_options = [
            ("Millimeters", "mm"),
            ("Centimeters", "cm"),
            ("Meters",      "m"),
            ("Inches",      "in"),
            ("Feet",        "ft"),
        ]
        for display, _code in self._unit_options:
            self._units_combo.addItem(display)
        # Default to Centimeters
        self._units_combo.setCurrentIndex(1)
        units_row.addWidget(self._units_combo)

        units_row.addStretch(1)
        fg_outer.addWidget(units_box)
        # Apply initial enabled state
        self._update_units_enabled()

        # ---- Axis conversion subsection ----
        axis_box = QtWidgets.QGroupBox("Axis conversion")
        axis_row = QtWidgets.QHBoxLayout(axis_box)
        axis_row.setContentsMargins(10, 14, 10, 8)
        axis_row.setSpacing(10)

        axis_lbl = QtWidgets.QLabel("Up axis:")
        axis_row.addWidget(axis_lbl)

        self._axis_combo = QtWidgets.QComboBox()
        # (display_name, internal_code) - the code is passed straight
        # to the FBX exporter's UpAxis parameter ("Z" or "Y").
        self._axis_options = [
            ("Z-up", "Z"),
            ("Y-up", "Y"),
        ]
        for display, _code in self._axis_options:
            self._axis_combo.addItem(display)
        # Default to Z-up
        self._axis_combo.setCurrentIndex(0)
        axis_row.addWidget(self._axis_combo)

        axis_row.addStretch(1)
        fg_outer.addWidget(axis_box)

        # ---- Media / format subsection ----
        media_box = QtWidgets.QGroupBox("Media / format")
        media_grid = QtWidgets.QGridLayout(media_box)
        media_grid.setContentsMargins(10, 14, 10, 8)
        media_grid.setHorizontalSpacing(20)
        media_grid.setVerticalSpacing(4)

        self._chk_embed_media = QtWidgets.QCheckBox("Embed media (textures)")
        self._chk_embed_media.setChecked(True)
        media_grid.addWidget(self._chk_embed_media, 0, 0)

        self._chk_ascii = QtWidgets.QCheckBox(
            "ASCII format (otherwise binary)")
        self._chk_ascii.setChecked(False)
        media_grid.addWidget(self._chk_ascii, 0, 1)

        fg_outer.addWidget(media_box)

        outer.addWidget(fbx_group)

        # ---- Log ----
        log_lbl = QtWidgets.QLabel("Log")
        log_lbl.setStyleSheet("color: #A0A0A0;")
        outer.addWidget(log_lbl)

        self._log_box = QtWidgets.QPlainTextEdit()
        self._log_box.setReadOnly(True)
        log_font = QtGui.QFont("Consolas")
        if not log_font.exactMatch():
            log_font = QtGui.QFont("Courier New")
        log_font.setStyleHint(QtGui.QFont.Monospace)
        log_font.setPointSize(9)
        self._log_box.setFont(log_font)
        self._log_box.setMinimumHeight(140)
        outer.addWidget(self._log_box, 1)

        # ---- Action buttons ----
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)

        self._export_btn = QtWidgets.QPushButton("Export")
        self._export_btn.setObjectName("accentButton")
        self._export_btn.setMinimumWidth(110)
        self._export_btn.clicked.connect(self._on_export)
        btn_row.addWidget(self._export_btn)

        close_btn = QtWidgets.QPushButton("Close")
        close_btn.setMinimumWidth(100)
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)

        outer.addLayout(btn_row)

        self._log("Ready. Select objects in Max or use 'Choose from scene'.")

    def _update_naming_hint(self):
        """Update the hint text under the strip-suffix checkbox."""
        if self._chk_strip_suffix.isChecked():
            self._naming_hint.setText(
                "Example: 'e1u1Rm1_Wall2M_022' -> 'e1u1Rm1_Wall2M.fbx'. "
                "Only the last _NNN at the end of the name is removed. "
                "Names that don't end in _NNN are exported as-is.")
        else:
            self._naming_hint.setText(
                "Object names will be used as-is for the output filename.")

    def _update_units_enabled(self):
        """Enable/disable the Scene Units dropdown based on whether the
        Automatic checkbox is checked. When Automatic is on, FBX uses
        the scene's current unit setting and the dropdown is irrelevant.
        """
        auto = self._chk_units_auto.isChecked()
        self._units_combo.setEnabled(not auto)

    # -- selection helpers --------------------------------------------------

    def _get_current_selection(self):
        """Return the current Max selection as a Python list of nodes."""
        sel = rt.getCurrentSelection()
        # getCurrentSelection returns a MaxScript array; iterate it
        out = []
        try:
            n = len(sel)
        except Exception:
            n = rt.execute("(getCurrentSelection()).count")
        for i in range(int(n)):
            out.append(sel[i])
        return out

    def _refresh_selection_banner(self):
        """Update the banner text to reflect the current Max selection."""
        try:
            sel = self._get_current_selection()
        except Exception as ex:
            self._sel_banner.setText(
                "Could not read selection: {}".format(ex))
            return

        count = len(sel)
        if count == 0:
            self._sel_banner.setText(
                "<b>No selection.</b> Select objects in Max and click "
                "Refresh, or click 'Choose from scene...' to make a "
                "selection now.")
        elif count == 1:
            self._sel_banner.setText(
                "<b>1 object selected:</b> {}".format(sel[0].name))
        else:
            names = [sel[i].name for i in range(min(3, count))]
            preview = ", ".join(names)
            if count > 3:
                preview += ", ... (+{} more)".format(count - 3)
            self._sel_banner.setText(
                "<b>{} objects selected:</b> {}".format(count, preview))

    def _on_choose_from_scene(self):
        """
        Show a modal info dialog telling the user to make their selection
        in Max, then come back. They can also adjust the dialog's options
        before confirming.
        """
        msg = QtWidgets.QMessageBox(self)
        msg.setStyleSheet(DARK_STYLESHEET)
        msg.setWindowTitle("Choose from scene")
        msg.setText(
            "Make your selection in Max now.\n\n"
            "When the selection is ready (and any export settings are "
            "the way you want them), click OK to proceed. Click Cancel "
            "to keep working.")
        msg.setStandardButtons(
            QtWidgets.QMessageBox.Ok | QtWidgets.QMessageBox.Cancel)
        result = msg.exec_()

        if result == QtWidgets.QMessageBox.Ok:
            self._refresh_selection_banner()
            # If after they clicked OK the selection is still empty, tell
            # them; otherwise the banner now reflects what they picked.
            sel = self._get_current_selection()
            if not sel:
                self._log("'Choose from scene' confirmed with empty "
                          "selection. Make a selection and try again.")

    # -- output folder ------------------------------------------------------

    def _on_browse_output(self):
        start_dir = self._output_dir or ""
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select output folder", start_dir)
        if not path:
            return
        self._output_dir = path
        self._out_edit.setText(path)
        self._log("Output folder: {}".format(path))

    # -- log helper ---------------------------------------------------------

    def _log(self, msg):
        ts = time.strftime("%H:%M:%S")
        self._log_box.appendPlainText("[{}] {}".format(ts, msg))
        bar = self._log_box.verticalScrollBar()
        bar.setValue(bar.maximum())
        QtWidgets.QApplication.processEvents()

    # -- the main export operation -----------------------------------------

    def _on_export(self):
        # Validate selection
        sel = self._get_current_selection()
        if not sel:
            self._log("ERROR: No objects selected. Select something in "
                      "Max first.")
            return

        # Validate output folder
        if not self._output_dir or not os.path.isdir(self._output_dir):
            self._log("ERROR: Please choose a valid output folder first.")
            return

        # Apply FBX settings (these persist as Max global state but we
        # re-apply each batch so the dialog's options always take effect)
        # Selected unit code from the dropdown (only used when
        # units_automatic is False, but we always pass it):
        unit_code = self._unit_options[
            self._units_combo.currentIndex()][1]
        axis_code = self._axis_options[
            self._axis_combo.currentIndex()][1]

        fbx_options = {
            # Geometry
            'smoothing_groups':       self._chk_smoothing.isChecked(),
            'turbosmooth':            self._chk_turbosmooth.isChecked(),
            'preserve_instances':     self._chk_preserve_instances.isChecked(),
            'selection_sets':         self._chk_selection_sets.isChecked(),
            'convert_dummies':        self._chk_convert_dummies.isChecked(),
            'triangulate':            self._chk_triangulate.isChecked(),
            'preserve_edge_orientation':
                self._chk_preserve_edge_orientation.isChecked(),
            # Include
            'cameras':                self._chk_cameras.isChecked(),
            'lights':                 self._chk_lights.isChecked(),
            # Animation (kept off; future option if you want it)
            'animation':              False,
            # Units
            'units_automatic':        self._chk_units_auto.isChecked(),
            'scene_units':            unit_code,
            # Axis
            'up_axis':                axis_code,
            # Media / format
            'embed_media':            self._chk_embed_media.isChecked(),
            'ascii_format':           self._chk_ascii.isChecked(),
        }
        try:
            configure_fbx_settings(fbx_options)
        except Exception as ex:
            self._log("ERROR: Could not configure FBX exporter: {}".format(ex))
            return

        # Save the user's current selection so we can restore it at the end
        saved_selection = list(sel)

        self._export_btn.setEnabled(False)
        try:
            self._run_export(sel)
        except Exception as ex:
            self._log("ERROR: {}".format(ex))
            for line in traceback.format_exc().splitlines():
                self._log("  " + line)
        finally:
            # Restore the user's original selection
            try:
                arr = rt.Array()
                for o in saved_selection:
                    if rt.isValidNode(o):
                        rt.append(arr, o)
                rt.select(arr)
            except Exception:
                pass
            self._export_btn.setEnabled(True)

    def _run_export(self, objects):
        """
        Main export loop. For each object:
          1. Determine output filename
          2. Check for collision; ask user if found
          3. Copy the object
          4. Move copy's pivot to origin
          5. Export the copy as FBX
          6. Delete the copy
        """
        t0 = time.time()
        n_total = len(objects)
        strip = self._chk_strip_suffix.isChecked()

        self._log("=" * 50)
        self._log("Exporting {} object(s)...".format(n_total))
        self._log("Output: {}".format(self._output_dir))
        self._log("-" * 50)

        # Counters
        n_exported = 0
        n_skipped = 0
        n_failed = 0
        n_empty_name = 0
        empty_name_decision = None  # None | 'ask' | 'skip_all'
        # User's standing decision when collisions hit; None means ask each time
        collision_decision = None  # None | 'overwrite' | 'skip'

        # Track filenames we've already written THIS batch — multiple
        # selected objects could produce the same stripped name.
        names_used = {}  # filename -> source object name (for log clarity)

        for idx, obj in enumerate(objects, 1):
            if not rt.isValidNode(obj):
                self._log("[{}/{}] (object no longer valid, skipped)".format(
                    idx, n_total))
                n_skipped += 1
                continue

            orig_name = obj.name
            if strip:
                stripped = strip_suffix(orig_name)
            else:
                stripped = orig_name

            # Empty name guard
            if not stripped:
                if empty_name_decision == 'skip_all':
                    self._log("[{}/{}] '{}' -> empty after strip, "
                              "skipping (apply-to-all)".format(
                                  idx, n_total, orig_name))
                    n_empty_name += 1
                    continue
                # Show popup
                msg = QtWidgets.QMessageBox(self)
                msg.setStyleSheet(DARK_STYLESHEET)
                msg.setWindowTitle("Empty filename after strip")
                msg.setText(
                    "Object '<b>{}</b>' becomes an empty filename after "
                    "stripping the trailing _NNN.<br><br>"
                    "Skipping this object. Continue with the rest?".format(
                        orig_name))
                msg.setStandardButtons(
                    QtWidgets.QMessageBox.Yes
                    | QtWidgets.QMessageBox.YesToAll
                    | QtWidgets.QMessageBox.Cancel)
                msg.setDefaultButton(QtWidgets.QMessageBox.YesToAll)
                result = msg.exec_()
                if result == QtWidgets.QMessageBox.YesToAll:
                    empty_name_decision = 'skip_all'
                elif result == QtWidgets.QMessageBox.Cancel:
                    self._log("Export cancelled by user.")
                    break
                self._log("[{}/{}] '{}' -> empty after strip, "
                          "skipped".format(idx, n_total, orig_name))
                n_empty_name += 1
                continue

            # Filename construction
            safe_name = sanitize_filename(stripped)
            filename = safe_name + ".fbx"
            out_path = os.path.join(self._output_dir, filename)

            # Same-batch collision detection — different objects in this
            # batch producing the same filename
            if filename in names_used:
                self._log("[{}/{}] '{}' -> '{}' COLLIDES with earlier "
                          "object '{}' in this batch".format(
                              idx, n_total, orig_name, filename,
                              names_used[filename]))
                action = self._resolve_collision(filename, collision_decision)
                if action[1]:  # apply_to_all was checked
                    collision_decision = action[0]
                if action[0] == CollisionDialog.SKIP:
                    self._log("  -> Skipped")
                    n_skipped += 1
                    continue
                # Overwrite: fall through and re-export (writes over the
                # FBX from earlier in this batch)

            # Disk collision detection
            elif os.path.exists(out_path):
                self._log("[{}/{}] '{}' -> '{}' already exists on disk".format(
                    idx, n_total, orig_name, filename))
                action = self._resolve_collision(filename, collision_decision)
                if action[1]:
                    collision_decision = action[0]
                if action[0] == CollisionDialog.SKIP:
                    self._log("  -> Skipped")
                    n_skipped += 1
                    continue
                # Overwrite: fall through

            # Do the export: copy -> move -> export -> delete
            copy_node = None
            try:
                # rt.copy creates a clone of the node. The new node is
                # named "Copy of <orig>" by default; we don't care since
                # the export filename was already chosen and we delete
                # the copy immediately after.
                copy_node = rt.copy(obj)
                # Move the copy's pivot (and geometry) to world origin
                copy_node.position = rt.Point3(0, 0, 0)

                ok = export_one_fbx(copy_node, out_path)
                if ok:
                    self._log("[{}/{}] '{}' -> {}".format(
                        idx, n_total, orig_name, filename))
                    names_used[filename] = orig_name
                    n_exported += 1
                else:
                    self._log("[{}/{}] '{}' -> FBX export FAILED for {}"
                              .format(idx, n_total, orig_name, filename))
                    n_failed += 1
            except Exception as ex:
                self._log("[{}/{}] '{}' -> error: {}".format(
                    idx, n_total, orig_name, ex))
                n_failed += 1
            finally:
                # Always delete the copy, even if export failed.
                if copy_node is not None and rt.isValidNode(copy_node):
                    try:
                        rt.delete(copy_node)
                    except Exception as ex:
                        self._log("  WARNING: could not delete temp copy "
                                  "of '{}': {}".format(orig_name, ex))

        elapsed = time.time() - t0
        self._log("-" * 50)
        self._log("Done in {:.2f}s. Exported: {}, Skipped: {}, "
                  "Empty-name: {}, Failed: {}".format(
                      elapsed, n_exported, n_skipped,
                      n_empty_name, n_failed))

    def _resolve_collision(self, filename, standing_decision):
        """
        Determine how to handle a filename collision. If the user has
        already chosen 'apply to all' from a previous popup, use that
        decision silently. Otherwise show the popup.

        Returns (action, apply_to_all) tuple where action is
        CollisionDialog.OVERWRITE or CollisionDialog.SKIP, and
        apply_to_all is the bool for whether to remember the choice.
        """
        if standing_decision is not None:
            # User previously checked 'apply to all'
            return (standing_decision, True)

        dlg = CollisionDialog(filename, parent=self)
        dlg.exec_()
        return (dlg.chosen_action, dlg.apply_to_all)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def show_ui():
    """
    Open the batch export dialog parented to Max's main window.

    Recommended invocation from the Max Python Listener:

        import sys
        sys.path.append(r"C:\\path\\to\\folder")
        import max_batch_export
        max_batch_export.show_ui()

    Reloading after edits during development:

        import importlib, max_batch_export
        importlib.reload(max_batch_export)
        max_batch_export.show_ui()
    """
    global _dialog_instance

    # Close any prior dialog instance
    if _dialog_instance is not None:
        try:
            _dialog_instance.close()
            _dialog_instance.deleteLater()
        except Exception:
            pass
        _dialog_instance = None

    parent = _max_main_window()
    _dialog_instance = BatchExportDialog(parent=parent)
    _dialog_instance.show()
    _dialog_instance.raise_()
    _dialog_instance.activateWindow()
    return _dialog_instance


if __name__ == "__main__":
    show_ui()