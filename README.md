# kicad-library

Personal KiCad 10 component library containing symbols, footprints, design blocks, 3D models, and project templates.

## Repository Structure

```text
kicad-library/
├── symbols/        # Symbol libraries (*.kicad_sym), e.g. ICs.kicad_sym, Modules.kicad_sym
├── footprints/     # Footprint libraries (*.pretty/), e.g. ICs.pretty, Modules.pretty
├── design-blocks/  # Design block libraries (*.kicad_blocks/), e.g. JF_Blocks.kicad_blocks
├── 3dmodels/       # 3D models (*.step / *.stp) organized by category
├── templates/      # Custom KiCad project templates
├── docs/           # Datasheets and reference documentation
└── scripts/        # Utility scripts (e.g. setup_kicad.py)
```

## Importing into KiCad 10

### 1. Clone the repository

```bash
git clone git@github.com:jorgeacf/kicad-library.git
```

Or via HTTPS:

```bash
git clone https://github.com/jorgeacf/kicad-library.git
```

### Quick Setup (Automated Script)

The cross-platform setup script [scripts/setup_kicad.py](scripts/setup_kicad.py) (zero dependencies, Python 3) configures KiCad 10 automatically:

- Sets `JF_KICAD_LIB` in `kicad_common.json`
- Registers all discovered symbol, footprint, and design block libraries using the `JF_` nickname prefix (e.g. `JF_ICs`, `JF_Blocks`)
- Creates timestamped `.bak` backups before modifying any existing KiCad configuration files
- Safely preserves existing libraries and is safe to re-run whenever new libraries are added

**Close KiCad 10 first** (it overwrites `kicad_common.json` on exit), then run from the repository root:

```bash
# Preview changes without modifying any files
python3 scripts/setup_kicad.py --dry-run

# Apply configuration
python3 scripts/setup_kicad.py
```

Useful flags:

| Flag | Description |
| --- | --- |
| `--dry-run` | Preview planned changes without editing files or creating backups |
| `--set-templates` | Also set `KICAD_USER_TEMPLATE_DIR` to `<repo>/templates` |
| `--project /path/to/project` | Register libraries in a project's local tables instead of global config (uses `${KIPRJMOD}` if the repo is inside the project) |
| `--kicad-version 10.0` | Target a specific KiCad config version folder (default: `10.0`) |
| `--prefix JF_` | Customize the library nickname prefix (default: `JF_`; skips names already starting with it) |
| `--uninstall` | Remove this repository's entries from KiCad's config and library tables |
| `--no-backup` | Skip creating timestamped `.bak` backup files |
| `--force` | Proceed even if KiCad appears to be running |

---

### Manual Setup

If you prefer to configure KiCad 10 manually instead of running the script:

#### 2. Configure a path variable (Recommended)

Defining a custom path variable keeps library tables and 3D model paths portable across machines.

1. Open the **KiCad 10 Project Manager**.
2. Go to **Preferences → Configure Paths…**
3. Click **+** to add a new path variable:
   - **Name:** `JF_KICAD_LIB`
   - **Path:** `<path/to/kicad-library>` (e.g. `/Users/<you>/dev/github/kicad-library`)
4. *(Optional)* If you use project templates from this repo, set `KICAD_USER_TEMPLATE_DIR` to `<path/to/kicad-library>/templates` (then access them via **File → New Project from Template…**).
5. Click **OK**.

#### 3. Add Symbol Libraries

1. Open **Preferences → Manage Symbol Libraries…** (from the Project Manager or Schematic Editor).
2. Select **Global Libraries** (available in all projects) or **Project Specific Libraries**.
3. Click the **folder icon** (Add existing library to table) or **+** (Add empty row) and add each `.kicad_sym` file in `symbols/`:

   | Nickname | Library Path | Library Format |
   | --- | --- | --- |
   | `JF_ICs` | `${JF_KICAD_LIB}/symbols/ICs.kicad_sym` | `KiCad` |
   | `JF_Modules` | `${JF_KICAD_LIB}/symbols/Modules.kicad_sym` | `KiCad` |

4. Click **OK**.

#### 4. Add Footprint Libraries

1. Open **Preferences → Manage Footprint Libraries…** (from the Project Manager or PCB Editor).
2. Select **Global Libraries** or **Project Specific Libraries**.
3. Add each `.pretty` folder in `footprints/`:

   | Nickname | Library Path | Library Format |
   | --- | --- | --- |
   | `JF_ICs` | `${JF_KICAD_LIB}/footprints/ICs.pretty` | `KiCad` |
   | `JF_Modules` | `${JF_KICAD_LIB}/footprints/Modules.pretty` | `KiCad` |

4. Click **OK**.

#### 5. Add Design Block Libraries

KiCad 10 supports design blocks (`.kicad_blocks` folders containing `.kicad_block` sub-circuits) in both the Schematic Editor and PCB Editor.

1. Open the **Schematic Editor** or **PCB Editor**.
2. Go to **Preferences → Manage Design Block Libraries…**
3. Select **Global Libraries** or **Project Specific Libraries**.
4. Add each `.kicad_blocks` folder in `design-blocks/`:

   | Nickname | Library Path | Library Format |
   | --- | --- | --- |
   | `JF_Blocks` | `${JF_KICAD_LIB}/design-blocks/JF_Blocks.kicad_blocks` | `KiCad` |

5. Click **OK**.
6. To place a block, open **View → Panels → Design Blocks** in the Schematic or PCB Editor and select a block (e.g. `ESC`).

#### 6. Using 3D Models

KiCad 10 standardizes on **STEP** (`.step` / `.stp`) 3D models. Once `JF_KICAD_LIB` is configured, link models in **Footprint Properties → 3D Models** using portable paths such as:

```text
${JF_KICAD_LIB}/3dmodels/ICs/<model>.step
```

## Optional: Per-Project Setup (Git Submodule)

For self-contained projects, add this repository as a submodule:

```bash
git submodule add git@github.com:jorgeacf/kicad-library.git libs/kicad-library
```

Then run `python3 libs/kicad-library/scripts/setup_kicad.py --project .` from the project root, or register the libraries manually under **Project Specific Libraries** using `${KIPRJMOD}` instead of `${JF_KICAD_LIB}` (for example, `${KIPRJMOD}/libs/kicad-library/symbols/ICs.kicad_sym`).

## Updating

Pull the latest changes in your cloned directory:

```bash
git pull
```

Changes inside already-registered libraries are picked up automatically by KiCad. If new `.kicad_sym`, `.pretty`, or `.kicad_blocks` libraries are added later, re-run `python3 scripts/setup_kicad.py` (with KiCad closed) or register them manually in the corresponding **Manage … Libraries** dialog.
