Crosscut-Rip Optimizer
======================

A simple crosscut and rip optimizer for cabinet makers.

Give it a CSV of cabinets; it breaks each cabinet into parts, lays the parts out on
plywood sheets using only full, straight (guillotine) cuts, and produces a numbered
cut plan as a PDF / PNGs / text.

Workflow it plans for
---------------------

1. **Track saw crosscuts** across the sheet split it into *panels* (Panel A, B, ...).
   Each crosscut is measured from the freshly cut end of the sheet.
2. **Table saw rips** along the grain split each panel into parts. Rips are listed with
   the fence setting; same-width rips are grouped to minimise fence moves.
3. **Trim cuts** (only when needed): a part shorter than its panel is cut to length.

Parts wider than the *max rip* (fence capacity, default 48") are flagged as track-saw
rips, with at most one per panel. 3/4" carcass parts and 1/4" backs are laid out on
separate sheets.

Assembly drawings
-----------------

Each cabinet also gets an assembly page (in the PDF, as ``assembly_<name>.png`` with
``--png-dir``, and on the GUI's *Assembly* tab):

* **Front** - open front, no doors, with overall width/height
* **Side section** - right side removed, showing how the bottom, top/top stringers,
  Back Top/Back Bottom, shelves and back go together, with overall depth/height
* **Isometric** - the assembled box from the front-right-top
* a parts table for one cabinet

Fine lines on every part show its grain direction (end-grain faces and 1/4" edges stay plain),
so the vertical and horizontal grain styles are easy to tell apart.

The drawings and the cut list come from the same 3D model (``cabinet_geometry`` in
``cutopt/cabinets.py``), so they always agree. Use ``--no-assembly`` to leave them out.

Edge banding
------------

``--edge-banding`` (GUI: *Edge banding (front edges)*) adds an edge banding section to
the summary: banded edges and feet per cabinet and for the whole CSV, plus how much to
buy (+1" per edge for trimming and +10% waste by default; ``--band-allowance``,
``--band-waste``) and how many rolls (``--band-roll``, default 50 ft). Banded edges are
the front edges of the sides, bottom, top, front top stringer and shelves. Banding
thickness is not deducted from cut sizes. The assembly drawings show banding in blue and
the parts table gets a "banded edge" column.

Install
-------

.. code-block:: bash

   pip install -e .          # installs the `cutopt` and `cutopt-gui` commands
   # or run without installing:  python -m cutopt ...   /   python -m cutopt.gui

Requires Python 3.10+ and matplotlib (Tkinter for the GUI).

Cabinet CSV
-----------

.. code-block:: text

   name,type,width,height,depth,qty,shelves
   Sink Base,base,36,30,24,1,0
   Wall 30,wall,30,30,12,2,2
   Pantry,tall,24,84,24,1,4

* ``type``: ``base`` | ``wall`` | ``tall`` (default ``base``)
* ``height``: box height, *not* including the toe kick
* ``depth``: box depth *including* the back
* Dimensions in inches: ``34.5``, ``34 1/2`` and ``34-1/2`` all work.
* Lines starting with ``#`` are ignored. See ``examples/kitchen.csv``.

Construction rules (frameless box, applied back)
------------------------------------------------

=============  ==============================  ===================================
Part           Length (along grain)            Width
=============  ==============================  ===================================
Side x2        height                          depth - back
Bottom         width - 2 x thickness           depth - back
Top            (wall/tall) width - 2 x thk      depth - back
Top strg. x2   (base) width - 2 x thk           4"
Back Top       width - 2 x thk                  8" (back is stapled to these)
Back Bottom    width - 2 x thk                  4"
Shelf x n      width - 2 x thk - 1/16"         depth - back - 1/8" *
Back (1/4")    height                          width
=============  ==============================  ===================================

Grain: by default the sides and back run vertically and every other part runs
horizontally. ``--grain-style horizontal`` (or *Grain style* in the GUI) runs every
part horizontally: sides front-to-back, back left-to-right. A part that can't fit
the sheet that way (e.g. the side of an 84" tall cabinet) is turned with a warning.

Group by cabinet: ``--group-by-cabinet`` (or the *Group cuts by cabinet* checkbox) cuts
the 3/4" parts cabinet by cabinet, in CSV order, so you can build one cabinet at a time.
Each panel (crosscut strip) holds one cabinet's parts and is labelled with it; a sheet
holds as many cabinets as fit, and parts that don't fit carry over to the next sheet.
Then offcuts are put to use: if a whole sheet can be saved by cutting its parts from
the scrap on other sheets (leftover width beside a panel, or leftover length at a sheet's
end), those parts move there and are marked OFFCUT with a red dashed outline. Turn this
off with ``--no-offcuts`` (GUI: *Use offcuts across cabinets*) for strict grouping.
1/4" backs are still packed together.

\* face-to-shelf depth (front of the box to the shelf's front edge), default 1/8";
set it with ``--shelf-setback`` or *Face-to-shelf depth* in the GUI.

These live in ``cutopt/cabinets.py`` (``cabinet_geometry``) if your style is different.

CLI
---

.. code-block:: bash

   cutopt examples/kitchen.csv                    # prints cut list, writes kitchen_cutplan.pdf
   cutopt cabs.csv -o plan.pdf --png-dir sheets --text cutlist.txt
   cutopt cabs.csv --max-rip 30 --kerf 3/32 --edge-trim 1/4 --no-grain

Options: ``--kerf`` (1/8), ``--max-rip`` (48), ``--sheet`` (96x48), ``--edge-trim`` (0),
``--thickness`` (3/4), ``--back-thickness`` (1/4), ``--top-stringer`` (4),
``--back-top`` (8), ``--back-bottom`` (4) (0 = none), ``--shelf-setback`` (1/8),
``--grain-style`` (vertical | horizontal), ``--group-by-cabinet``, ``--no-offcuts``, ``--edge-banding``, ``--no-grain``, ``--no-assembly``.

GUI
---

.. code-block:: bash

   cutopt-gui [cabinets.csv]

Pick a CSV, adjust settings, click **Optimize**, step through the cut sheets and the
assembly drawings, export.

Tests
-----

.. code-block:: bash

   python -m pytest

License
-------

MIT - see ``LICENSE``.
