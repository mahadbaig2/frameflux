# C — Compact Pilot Sign-Off Packet (CVAT Task #2 / Job #2)

- **Status:** Drafted / Awaiting Human Sign-Off (`human_reviewed_pallet_labels: false`, CVAT Job #2 `state=new`, `stage=annotation`)
- **Task / Job:** `http://127.0.0.1:8080/tasks/2/jobs/2` (`28` frames total, `120` shapes across `27` annotated frames; `frame 26` has `0` shapes)
- **Shape Breakdown (`120` total):**
  - Upstream drafted (`96`): `person` (`52`), `forklift` (`26`), `pallet_truck` (`12`), `unknown` (`6`)
  - Pilot `pallet`/`box` drafts (`24` across frames `15, 16, 20, 22, 27`): `pallet` (`12`), `box` (`12`)
- **Policy Reference:** `ml/configs/taxonomy.yaml` (`unknown_label_policy: preserve_as_unknown_never_treat_as_verified_negative`, `ignore_region_policy: exclude_from_positive_and_negative_loss_and_eval`, `unannotated_frame_policy: unknown_coverage_not_negative`)

---

## 1. Direct CVAT Links for the 9 Pilot Frames

| Frame | Sample Image | Shapes (`total`) | Direct CVAT Link | Review Focus |
|---:|---|---:|---|---|
| `0` | `grp_smartspaces_017_Camera_0000_f000000.jpg` | `3` (`1` forklift, `1` pallet_truck, `1` person) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=0 | Partial forklift tines in bottom-right corner (`x≈1715..1920, y≈900..1080`) |
| `1` | `grp_smartspaces_017_Camera_0000_f000090.jpg` | `5` (`2` forklift, `1` pallet_truck, `2` person) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=1 | Baseline `forklift` / `pallet_truck` / `person` framing |
| `4` | `grp_smartspaces_017_Camera_0001_f000000.jpg` | `3` (`2` forklift, `1` pallet_truck) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=4 | Partial forklift tines bottom-center (`x≈735..950`) & edge `forklift` `id=67` (`[35,1019,242,1079]`) |
| `7` | `grp_smartspaces_017_Camera_0001_f003150.jpg` | `5` (`2` forklift, `1` pallet_truck, `2` person) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=7 | Small edge `person` (`28x41 px`) & multi-object overlap |
| `15` | `grp_smartspaces_022_Camera_0000_f006118.jpg` | `5` (`2` pallet, `3` box) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=15 | Foreground `pallet`/`box` vs dense distant racks |
| `16` | `grp_smartspaces_022_Camera_0001_f003061.jpg` | `9` (`1` forklift, `1` pallet, `3` box, `3` person, `1` unknown) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=16 | **1px forklift sliver** `id=14` (`[964,128,965,164]`, `1x36 px`) + dense racks |
| `20` | `grp_smartspaces_022_Camera_0002_f000000.jpg` | `5` (`3` pallet, `2` box) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=20 | Dense distant racks vs foreground `pallet`/`box` |
| `22` | `grp_smartspaces_022_Camera_0002_f001518.jpg` | `11` (`3` pallet, `1` box, `6` person, `1` unknown) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=22 | Dense distant racks + `unknown` + multiple `person` |
| `27` | `grp_smartspaces_022_Camera_0003_f000598.jpg` | `7` (`3` pallet, `3` box, `1` unknown) | http://127.0.0.1:8080/tasks/2/jobs/2?frame=27 | Dense distant racks + `unknown` |

---

## 2. Proposed Dispositions for Pilot Edge Cases

1. **Partial forklift tines in frames `0` and `4`:**
   - **Observation:** Frame `0` has two unannotated forklift tines protruding at the bottom-right (`x≈1715..1920, y≈900..1080`) with no chassis/mast visible. Frame `4` has two unannotated tines at bottom-center (`x≈735..950, y≈990..1080`) and a small edge-clipped `forklift` box `id=67` (`[35, 1019, 242, 1079]`) at bottom-left.
   - **Proposed Disposition:** Do **not** label isolated edge-protruding tines (<25% of vehicle body/mast visible) as positive `forklift` instances. Cover isolated tines with an `ignore` box (`ignore_region_policy: exclude_from_positive_and_negative_loss_and_eval`) so the model is neither trained to predict `forklift` from two bare tines nor penalized for firing/not firing on them. Apply the same threshold consistently to `id=67` in frame `4` (convert to `ignore` if deemed insufficient vehicle context).

2. **1px forklift sliver in frame `16`:**
   - **Observation:** Shape `id=14` (`forklift`, `bbox=[964.0, 128.0, 965.0, 164.0]`) is `1.0 x 36.0 px` (`36.0 px²`, `0.000017` normalized area) — an upstream 3D-projection sliver in the far aisle.
   - **Proposed Disposition:** Reclassify `id=14` from `forklift` to `ignore` (or replace with `ignore`). A 1px-wide sliver cannot be reliably distinguished visually and will degrade detector precision if kept as a positive `forklift` target.

3. **Dense distant racks in frames `15, 16, 20, 22, 27`:**
   - **Observation:** Foreground and clear midground `pallet` (`12`) and `box` (`12`) instances are drafted, while high-density distant rack bays contain dozens of stacked cartons and pallets left unannotated.
   - **Proposed Disposition:** Do **not** exhaustively annotate tiny/heavily occluded distant rack items. Preserve unannotated dense rack areas with `ignore` region boxes (and retain existing `unknown` boxes) under `unknown_label_policy` / `ignore_region_policy` so unannotated rack items are never treated as verified negatives.

---

## 3. Suggested Batch-Wide Rules for the Full Queue (`1,372` Remaining Frames)

1. **Sub-minimum sliver cutoff:** Reclassify any upstream box with `width < 8 px` or `height < 8 px` (including 1px projection slivers) to `ignore`.
2. **Truncated edge-vehicle rule:** Label `forklift` / `pallet_truck` as positive only when ≥ 25% of the chassis/mast/body is visible; mark isolated protruding tines or tiny border clips as `ignore`.
3. **Dense rack & unannotated-region rule:** Annotate clearly separable foreground/midground `pallet` and `box` instances; cover unannotated dense rack bays with `ignore` boxes so they are excluded from negative loss/eval (`unannotated_frame_policy: unknown_coverage_not_negative`).
4. **Gate & hygiene rule:** Keep `human_reviewed_pallet_labels: false` until human reviewers complete sign-off; never embed CVAT credentials in dataset bundles or Git.
