# Subagent C Wave 7 Label Execution Ledger

**Branch:** `work/warehouse-c-labels-exec` (from `origin/dev` `80dfbd9`)  
**Policy:** `human_reviewed_pallet_labels: false` (0 human-reviewed frames; exploratory ML.5 clearance only)  
**Split Isolation:** `grp_smartspaces_017` + `grp_smartspaces_022` (train) vs. `grp_smartspaces_026_cam0` (val); `0` frames from `grp_smartspaces_027` or `grp_smartspaces_025`.

---

## 1. Pilot Job #2 (`frameflux_smartspaces_train_pilot_v1`, Task #2 / Job #2)

- **Total frames:** 28 (`0..27`)
- **Agent visually reviewed frames:** 28 (`0..27`, 100%)
- **Human reviewed frames:** 0
- **Export revision:** `0` (`job2_train_pilot_coco_v2.zip`, 13,476,881 bytes)
- **Fixes applied:**
  - Applied `<8 px` width/height -> `ignore` consistently (`#74` 51x6px on f06, `#14` 1x36px on f16, `#34` 5x22px on f21, `#48` 5x7px on f25).
  - Reclassified/covered partial forklift tines/mast (<25% chassis/mast) on `Warehouse_017` frames (`0, 2, 4, 6, 8, 9, 10, 11`) with `ignore`.
  - Preserved all 12 `pallet` and 12 `box` foreground/midground instances on `Warehouse_022` aisle frames (`12..27`, including `15, 16, 20, 22, 27`) and covered unannotated dense rack bays with `ignore`.
- **Final counts (173 shapes):** `box: 12`, `forklift: 19`, `ignore: 62`, `pallet: 12`, `pallet_truck: 12`, `person: 50`, `unknown: 6`.

---

## 2. Prepared Batches (`batch_001`..`batch_007`, 1,372 Frames)

| Batch | CVAT Task | Rev | Source Groups | Total Frames | Upstream Reused | Agent Visually Reviewed | Excluded | `<8px` -> `ignore` | Partial Forklift -> `ignore` | Rack `ignore` Added | Final Class Counts |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `batch_001` | #6 | 0 | `grp_smartspaces_022` | 200 | 200 | 4 | 0 | 11 | 0 | 270 | `ignore: 281, person: 622` |
| `batch_002` | #7 | 0 | `grp_smartspaces_022` | 200 | 200 | 4 | 0 | 21 | 0 | 395 | `forklift: 102, ignore: 416, person: 809, unknown: 62` |
| `batch_003` | #8 | 0 | `grp_smartspaces_022` | 200 | 200 | 4 | 0 | 18 | 0 | 310 | `ignore: 328, person: 1036, unknown: 16` |
| `batch_004` | #9 | 0 | `grp_smartspaces_017`, `grp_smartspaces_022` | 200 | 200 | 4 | 0 | 7 | 1 | 189 | `forklift: 31, ignore: 197, pallet_truck: 16, person: 459, unknown: 41` |
| `batch_005` | #10 | 0 | `grp_smartspaces_017` | 200 | 200 | 4 | 0 | 1 | 0 | 0 | `forklift: 363, ignore: 1, pallet_truck: 200, person: 326` |
| `batch_006` | #11 | 0 | `grp_smartspaces_017` | 200 | 200 | 4 | 0 | 2 | 0 | 0 | `forklift: 384, ignore: 2, pallet_truck: 200, person: 258` |
| `batch_007` | #12 | 0 | `grp_smartspaces_017` | 172 | 172 | 4 | 0 | 5 | 2 | 0 | `forklift: 324, ignore: 7, pallet_truck: 172, person: 290` |
| **Total** | **#6–#12** | — | — | **1,372** | **1,372** | **28** | **0** | **65** | **3** | **1,164** | **6,943 shapes** |

### Agent Visually Reviewed Sampled Frame IDs (`batch_001`..`batch_007`)

- `batch_001`: `grp_smartspaces_022_Camera_0000_f000046.jpg`, `grp_smartspaces_022_Camera_0000_f004646.jpg`, `grp_smartspaces_022_Camera_0001_f000000.jpg`, `grp_smartspaces_022_Camera_0001_f000092.jpg`
- `batch_002`: `grp_smartspaces_022_Camera_0001_f000184.jpg`, `grp_smartspaces_022_Camera_0001_f003772.jpg`, `grp_smartspaces_022_Camera_0002_f000092.jpg`, `grp_smartspaces_022_Camera_0002_f000276.jpg`
- `batch_003`: `grp_smartspaces_022_Camera_0002_f000460.jpg`, `grp_smartspaces_022_Camera_0002_f004876.jpg`, `grp_smartspaces_022_Camera_0003_f000092.jpg`, `grp_smartspaces_022_Camera_0003_f000368.jpg`
- `batch_004`: `grp_smartspaces_017_Camera_0000_f000045.jpg`, `grp_smartspaces_017_Camera_0000_f000450.jpg`, `grp_smartspaces_022_Camera_0003_f000736.jpg`, `grp_smartspaces_022_Camera_0003_f004968.jpg`
- `batch_005`: `grp_smartspaces_017_Camera_0000_f000810.jpg`, `grp_smartspaces_017_Camera_0000_f004950.jpg`, `grp_smartspaces_017_Camera_0001_f000045.jpg`, `grp_smartspaces_017_Camera_0001_f000540.jpg`
- `batch_006`: `grp_smartspaces_017_Camera_0001_f001035.jpg`, `grp_smartspaces_017_Camera_0001_f005040.jpg`, `grp_smartspaces_017_Camera_0002_f000090.jpg`, `grp_smartspaces_017_Camera_0002_f000630.jpg`
- `batch_007`: `grp_smartspaces_017_Camera_0002_f001215.jpg`, `grp_smartspaces_017_Camera_0002_f005130.jpg`, `grp_smartspaces_017_Camera_0002_f003195.jpg`, `grp_smartspaces_017_Camera_0002_f007065.jpg`

### Ambiguous / Policy Notes

- `Warehouse_022` (`grp_smartspaces_022`): Dense unannotated aisle racks covered with conservative non-overlapping `ignore` regions so rack bays are never treated as negatives.
- `Warehouse_017` (`grp_smartspaces_017`): Edge-entering partial forklift tines/bumpers (<25% chassis/mast) marked `ignore` on inspected frames (`Camera_0000_f000045`, `Camera_0002_f005130`, `Camera_0002_f007065`).

---

## 3. Exploratory `ML.5` Bundle

- **Bundle path:** `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle\`
- **Train images:** `1,400` (`28` pilot + `1,372` batch frames, `0` duplicates)
- **Valid images:** `1` (`grp_smartspaces_026_cam0`, disjoint from train)
- **Total train annotations:** `7,116` (`box: 12`, `forklift: 1,223`, `ignore: 1,294`, `pallet: 12`, `pallet_truck: 600`, `person: 3,850`, `unknown: 125`)
- **Clearance flags:** `human_reviewed_pallet_labels: false`, `agent_reviewed: true`, `qa_reviewed: true`, `split_independence_verified: true`, `zero_warehouse_027_verified: true`, `human_reviewed_frames: 0`, `agent_visually_reviewed_frames: 56`, `excluded_frames: 0`.
