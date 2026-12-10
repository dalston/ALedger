# Project Status — Architecture Review — Organization Ledger
> Updated: 2026-04-30T17:30:11 | Progress: 18/54 (33%)

## 20 — Project-Wide Improvements (Ten Features + Cleanup + Audit) (`20-improvements`)
> Status: in_progress | 18/54 (33%)

| Step | Done | Total | Status |
|------|------|-------|--------|
| Step 1 — Step 0.1 Foundation — feature-flag config | 0 | 1 | … |
| Step 2 — Step 0.2 Foundation — atomic-write + state helpers | 1 | 1 | ✓ |
| Step 3 — Step 0.3 Foundation — checkpoint test sweep | 1 | 1 | ✓ |
| Step 4 — Step 1.1 Auto-reconcile — policy module | 1 | 1 | ✓ |
| Step 5 — Step 1.2 Auto-reconcile — pipeline integration | 0 | 1 | … |
| Step 6 — Step 1.3 Auto-reconcile — review-screen integration | 0 | 1 | … |
| Step 7 — Step 1.4 Auto-reconcile — tests | 1 | 1 | ✓ |
| Step 8 — Step 2.1 Templates — template store | 0 | 1 | … |
| Step 9 — Step 2.2 Templates — CLI surface | 0 | 1 | … |
| Step 10 — Step 2.3 Templates — TUI integration | 0 | 1 | … |
| Step 11 — Step 2.4 Templates — web integration | 0 | 1 | … |
| Step 12 — Step 2.5 Templates — tests | 0 | 1 | … |
| Step 13 — Step 3.1 Burn-down — compute module | 0 | 1 | … |
| Step 14 — Step 3.2 Burn-down — CLI report | 1 | 1 | ✓ |
| Step 15 — Step 3.3 Burn-down — web dashboard | 0 | 1 | … |
| Step 16 — Step 3.4 Burn-down — tests | 0 | 1 | … |
| Step 17 — Step 4.1 Embeddings — cache | 1 | 1 | ✓ |
| Step 18 — Step 4.2 Embeddings — categorizer integration | 0 | 1 | … |
| Step 19 — Step 4.3 Embeddings — recategorize plumbing | 1 | 1 | ✓ |
| Step 20 — Step 4.4 Embeddings — tests | 0 | 1 | … |
| Step 21 — Step 5.1 PWA — manifest + icons | 1 | 1 | ✓ |
| Step 22 — Step 5.2 PWA — service worker | 0 | 1 | … |
| Step 23 — Step 5.3 PWA — server wiring | 0 | 1 | … |
| Step 24 — Step 5.4 PWA — offline conflict resolution | 1 | 1 | ✓ |
| Step 25 — Step 5.5 PWA — tests | 0 | 1 | … |
| Step 26 — Step 6.1 Receipt OCR — OCR module | 1 | 1 | ✓ |
| Step 27 — Step 6.2 Receipt OCR — CLI subcommand | 0 | 1 | … |
| Step 28 — Step 6.3 Receipt OCR — web upload | 1 | 1 | ✓ |
| Step 29 — Step 6.4 Receipt OCR — tests | 1 | 1 | ✓ |
| Step 30 — Step 7.1 Multi-account — account registry | 1 | 1 | ✓ |
| Step 31 — Step 7.2 Multi-account — generalize hardcodes | 0 | 1 | … |
| Step 32 — Step 7.3 Multi-account — per-account import dispatcher | 0 | 1 | … |
| Step 33 — Step 7.4 Multi-account — tests | 1 | 1 | ✓ |
| Step 34 — Step 8.1 Anomaly detection — compute module | 1 | 1 | ✓ |
| Step 35 — Step 8.2 Anomaly detection — CLI surface | 0 | 1 | … |
| Step 36 — Step 8.3 Anomaly detection — web banner | 0 | 1 | … |
| Step 37 — Step 8.4 Anomaly detection — tests | 0 | 1 | … |
| Step 38 — Step 9.1 Tax export — compute module | 0 | 1 | … |
| Step 39 — Step 9.2 Tax export — renderers | 0 | 1 | … |
| Step 40 — Step 9.3 Tax export — CLI subcommand | 1 | 1 | ✓ |
| Step 41 — Step 9.4 Tax export — tests | 1 | 1 | ✓ |
| Step 42 — Step 10.1 TUI harness — curses pty harness | 1 | 1 | ✓ |
| Step 43 — Step 10.2 TUI harness — smoke tests for each large TUI | 0 | 1 | … |
| Step 44 — Step 10.3 TUI harness — CI marker | 0 | 1 | … |
| Step 45 — Step 10.4 TUI harness — tests-of-the-tests | 0 | 1 | … |
| Step 46 — Step 11.1 Cleanup — inventory | 0 | 1 | … |
| Step 47 — Step 11.2 Cleanup — dead-code removal | 0 | 1 | … |
| Step 48 — Step 11.3 Cleanup — de-duplication | 0 | 1 | … |
| Step 49 — Step 11.4 Cleanup — module simplification | 0 | 1 | … |
| Step 50 — Step 11.5 Cleanup — final test sweep | 0 | 1 | … |
| Step 51 — Step 12.1 Audit — disciplines pass | 0 | 1 | … |
| Step 52 — Step 12.2 Audit — follow-up plan generation | 0 | 1 | … |
| Step 53 — Step 12.3 Audit — supply-chain check | 0 | 1 | … |
| Step 54 — Step 12.4 Audit — verification | 0 | 1 | … |

## Task Details

| ID | Name | State | Backend | Duration | Tokens |
|-----|------|-------|---------|----------|--------|
| 20-improvements/step-1.1 | Step 0.1 Foundation — feature-flag confi | failed | crush | 529s | — |
| 20-improvements/step-10.1 | Step 2.3 Templates — TUI integration | failed | crush | 529s | — |
| 20-improvements/step-11.1 | Step 2.4 Templates — web integration | failed | crush | 471s | — |
| 20-improvements/step-12.1 | Step 2.5 Templates — tests | failed | crush | 529s | — |
| 20-improvements/step-13.1 | Step 3.1 Burn-down — compute module | ready | crush | 152s | — |
| 20-improvements/step-14.1 | Step 3.2 Burn-down — CLI report | completed | crush | 394s | — |
| 20-improvements/step-15.1 | Step 3.3 Burn-down — web dashboard | ready | crush | 471s | — |
| 20-improvements/step-16.1 | Step 3.4 Burn-down — tests | ready | crush | 152s | — |
| 20-improvements/step-17.1 | Step 4.1 Embeddings — cache | completed | crush | 65s | — |
| 20-improvements/step-18.1 | Step 4.2 Embeddings — categorizer integr | ready | crush | 152s | — |
| 20-improvements/step-19.1 | Step 4.3 Embeddings — recategorize plumb | completed | crush | 57s | — |
| 20-improvements/step-2.1 | Step 0.2 Foundation — atomic-write + sta | completed | crush | 320s | — |
| 20-improvements/step-20.1 | Step 4.4 Embeddings — tests | ready | crush | 152s | — |
| 20-improvements/step-21.1 | Step 5.1 PWA — manifest + icons | completed | crush | 138s | — |
| 20-improvements/step-22.1 | Step 5.2 PWA — service worker | pending | — | — | — |
| 20-improvements/step-23.1 | Step 5.3 PWA — server wiring | ready | crush | 152s | — |
| 20-improvements/step-24.1 | Step 5.4 PWA — offline conflict resoluti | completed | crush | 72s | — |
| 20-improvements/step-25.1 | Step 5.5 PWA — tests | ready | crush | 152s | — |
| 20-improvements/step-26.1 | Step 6.1 Receipt OCR — OCR module | completed | crush | 82s | — |
| 20-improvements/step-27.1 | Step 6.2 Receipt OCR — CLI subcommand | pending | — | — | — |
| 20-improvements/step-28.1 | Step 6.3 Receipt OCR — web upload | completed | crush | 556s | — |
| 20-improvements/step-29.1 | Step 6.4 Receipt OCR — tests | completed | crush | 173s | — |
| 20-improvements/step-3.1 | Step 0.3 Foundation — checkpoint test sw | completed | crush | 71s | — |
| 20-improvements/step-30.1 | Step 7.1 Multi-account — account registr | completed | crush | 357s | — |
| 20-improvements/step-31.1 | Step 7.2 Multi-account — generalize hard | ready | — | — | — |
| 20-improvements/step-32.1 | Step 7.3 Multi-account — per-account imp | ready | — | — | — |
| 20-improvements/step-33.1 | Step 7.4 Multi-account — tests | completed | crush | 283s | — |
| 20-improvements/step-34.1 | Step 8.1 Anomaly detection — compute mod | completed | crush | 231s | — |
| 20-improvements/step-35.1 | Step 8.2 Anomaly detection — CLI surface | pending | — | — | — |
| 20-improvements/step-36.1 | Step 8.3 Anomaly detection — web banner | pending | — | — | — |
| 20-improvements/step-37.1 | Step 8.4 Anomaly detection — tests | ready | — | — | — |
| 20-improvements/step-38.1 | Step 9.1 Tax export — compute module | ready | — | — | — |
| 20-improvements/step-39.1 | Step 9.2 Tax export — renderers | pending | — | — | — |
| 20-improvements/step-4.1 | Step 1.1 Auto-reconcile — policy module | completed | crush | 344s | — |
| 20-improvements/step-40.1 | Step 9.3 Tax export — CLI subcommand | completed | crush | 98s | — |
| 20-improvements/step-41.1 | Step 9.4 Tax export — tests | completed | crush | 43s | — |
| 20-improvements/step-42.1 | Step 10.1 TUI harness — curses pty harne | completed | crush | 75s | — |
| 20-improvements/step-43.1 | Step 10.2 TUI harness — smoke tests for  | pending | — | — | — |
| 20-improvements/step-44.1 | Step 10.3 TUI harness — CI marker | pending | — | — | — |
| 20-improvements/step-45.1 | Step 10.4 TUI harness — tests-of-the-tes | ready | — | — | — |
| 20-improvements/step-46.1 | Step 11.1 Cleanup — inventory | ready | — | — | — |
| 20-improvements/step-47.1 | Step 11.2 Cleanup — dead-code removal | pending | — | — | — |
| 20-improvements/step-48.1 | Step 11.3 Cleanup — de-duplication | pending | — | — | — |
| 20-improvements/step-49.1 | Step 11.4 Cleanup — module simplificatio | pending | — | — | — |
| 20-improvements/step-5.1 | Step 1.2 Auto-reconcile — pipeline integ | pending | — | — | — |
| 20-improvements/step-50.1 | Step 11.5 Cleanup — final test sweep | ready | — | — | — |
| 20-improvements/step-51.1 | Step 12.1 Audit — disciplines pass | ready | — | — | — |
| 20-improvements/step-52.1 | Step 12.2 Audit — follow-up plan generat | pending | — | — | — |
| 20-improvements/step-53.1 | Step 12.3 Audit — supply-chain check | pending | — | — | — |
| 20-improvements/step-54.1 | Step 12.4 Audit — verification | ready | — | — | — |
| 20-improvements/step-6.1 | Step 1.3 Auto-reconcile — review-screen  | failed | crush | 471s | — |
| 20-improvements/step-7.1 | Step 1.4 Auto-reconcile — tests | completed | crush | 154s | — |
| 20-improvements/step-8.1 | Step 2.1 Templates — template store | failed | crush | 529s | — |
| 20-improvements/step-9.1 | Step 2.2 Templates — CLI surface | failed | crush | 529s | — |

## Flow Chart

```mermaid
flowchart TD
    classDef done fill:#4CAF50,stroke:#388E3C,color:#fff
    classDef running fill:#2196F3,stroke:#1565C0,color:#fff
    classDef pending fill:#9E9E9E,stroke:#616161,color:#fff
    classDef failed fill:#F44336,stroke:#C62828,color:#fff
    classDef blocked fill:#FF9800,stroke:#E65100,color:#fff

    subgraph 20_improvements["20 — Project-Wide Improvements (Ten Features + Cleanup + Audit)"]
        subgraph 20_improvements_Step 1 — Step 0_1 Foundation — feature_flag config["Step 1 — Step 0.1 Foundation — feature-flag config"]
            20_improvements__step_1_1["Step 0.1 Foundation — feature-flag confi"]:::failed
        end
        subgraph 20_improvements_Step 2 — Step 0_2 Foundation — atomic_write + state helpers["Step 2 — Step 0.2 Foundation — atomic-write + state helpers"]
            20_improvements__step_2_1["Step 0.2 Foundation — atomic-write + sta"]:::done
        end
        subgraph 20_improvements_Step 3 — Step 0_3 Foundation — checkpoint test sweep["Step 3 — Step 0.3 Foundation — checkpoint test sweep"]
            20_improvements__step_3_1["Step 0.3 Foundation — checkpoint test sw"]:::done
        end
        subgraph 20_improvements_Step 4 — Step 1_1 Auto_reconcile — policy module["Step 4 — Step 1.1 Auto-reconcile — policy module"]
            20_improvements__step_4_1["Step 1.1 Auto-reconcile — policy module"]:::done
        end
        subgraph 20_improvements_Step 5 — Step 1_2 Auto_reconcile — pipeline integration["Step 5 — Step 1.2 Auto-reconcile — pipeline integration"]
            20_improvements__step_5_1["Step 1.2 Auto-reconcile — pipeline integ"]:::pending
        end
        subgraph 20_improvements_Step 6 — Step 1_3 Auto_reconcile — review_screen integration["Step 6 — Step 1.3 Auto-reconcile — review-screen integration"]
            20_improvements__step_6_1["Step 1.3 Auto-reconcile — review-screen "]:::failed
        end
        subgraph 20_improvements_Step 7 — Step 1_4 Auto_reconcile — tests["Step 7 — Step 1.4 Auto-reconcile — tests"]
            20_improvements__step_7_1["Step 1.4 Auto-reconcile — tests"]:::done
        end
        subgraph 20_improvements_Step 8 — Step 2_1 Templates — template store["Step 8 — Step 2.1 Templates — template store"]
            20_improvements__step_8_1["Step 2.1 Templates — template store"]:::failed
        end
        subgraph 20_improvements_Step 9 — Step 2_2 Templates — CLI surface["Step 9 — Step 2.2 Templates — CLI surface"]
            20_improvements__step_9_1["Step 2.2 Templates — CLI surface"]:::failed
        end
        subgraph 20_improvements_Step 10 — Step 2_3 Templates — TUI integration["Step 10 — Step 2.3 Templates — TUI integration"]
            20_improvements__step_10_1["Step 2.3 Templates — TUI integration"]:::failed
        end
        subgraph 20_improvements_Step 11 — Step 2_4 Templates — web integration["Step 11 — Step 2.4 Templates — web integration"]
            20_improvements__step_11_1["Step 2.4 Templates — web integration"]:::failed
        end
        subgraph 20_improvements_Step 12 — Step 2_5 Templates — tests["Step 12 — Step 2.5 Templates — tests"]
            20_improvements__step_12_1["Step 2.5 Templates — tests"]:::failed
        end
        subgraph 20_improvements_Step 13 — Step 3_1 Burn_down — compute module["Step 13 — Step 3.1 Burn-down — compute module"]
            20_improvements__step_13_1["Step 3.1 Burn-down — compute module"]:::pending
        end
        subgraph 20_improvements_Step 14 — Step 3_2 Burn_down — CLI report["Step 14 — Step 3.2 Burn-down — CLI report"]
            20_improvements__step_14_1["Step 3.2 Burn-down — CLI report"]:::done
        end
        subgraph 20_improvements_Step 15 — Step 3_3 Burn_down — web dashboard["Step 15 — Step 3.3 Burn-down — web dashboard"]
            20_improvements__step_15_1["Step 3.3 Burn-down — web dashboard"]:::pending
        end
        subgraph 20_improvements_Step 16 — Step 3_4 Burn_down — tests["Step 16 — Step 3.4 Burn-down — tests"]
            20_improvements__step_16_1["Step 3.4 Burn-down — tests"]:::pending
        end
        subgraph 20_improvements_Step 17 — Step 4_1 Embeddings — cache["Step 17 — Step 4.1 Embeddings — cache"]
            20_improvements__step_17_1["Step 4.1 Embeddings — cache"]:::done
        end
        subgraph 20_improvements_Step 18 — Step 4_2 Embeddings — categorizer integration["Step 18 — Step 4.2 Embeddings — categorizer integration"]
            20_improvements__step_18_1["Step 4.2 Embeddings — categorizer integr"]:::pending
        end
        subgraph 20_improvements_Step 19 — Step 4_3 Embeddings — recategorize plumbing["Step 19 — Step 4.3 Embeddings — recategorize plumbing"]
            20_improvements__step_19_1["Step 4.3 Embeddings — recategorize plumb"]:::done
        end
        subgraph 20_improvements_Step 20 — Step 4_4 Embeddings — tests["Step 20 — Step 4.4 Embeddings — tests"]
            20_improvements__step_20_1["Step 4.4 Embeddings — tests"]:::pending
        end
        subgraph 20_improvements_Step 21 — Step 5_1 PWA — manifest + icons["Step 21 — Step 5.1 PWA — manifest + icons"]
            20_improvements__step_21_1["Step 5.1 PWA — manifest + icons"]:::done
        end
        subgraph 20_improvements_Step 22 — Step 5_2 PWA — service worker["Step 22 — Step 5.2 PWA — service worker"]
            20_improvements__step_22_1["Step 5.2 PWA — service worker"]:::pending
        end
        subgraph 20_improvements_Step 23 — Step 5_3 PWA — server wiring["Step 23 — Step 5.3 PWA — server wiring"]
            20_improvements__step_23_1["Step 5.3 PWA — server wiring"]:::pending
        end
        subgraph 20_improvements_Step 24 — Step 5_4 PWA — offline conflict resolution["Step 24 — Step 5.4 PWA — offline conflict resolution"]
            20_improvements__step_24_1["Step 5.4 PWA — offline conflict resoluti"]:::done
        end
        subgraph 20_improvements_Step 25 — Step 5_5 PWA — tests["Step 25 — Step 5.5 PWA — tests"]
            20_improvements__step_25_1["Step 5.5 PWA — tests"]:::pending
        end
        subgraph 20_improvements_Step 26 — Step 6_1 Receipt OCR — OCR module["Step 26 — Step 6.1 Receipt OCR — OCR module"]
            20_improvements__step_26_1["Step 6.1 Receipt OCR — OCR module"]:::done
        end
        subgraph 20_improvements_Step 27 — Step 6_2 Receipt OCR — CLI subcommand["Step 27 — Step 6.2 Receipt OCR — CLI subcommand"]
            20_improvements__step_27_1["Step 6.2 Receipt OCR — CLI subcommand"]:::pending
        end
        subgraph 20_improvements_Step 28 — Step 6_3 Receipt OCR — web upload["Step 28 — Step 6.3 Receipt OCR — web upload"]
            20_improvements__step_28_1["Step 6.3 Receipt OCR — web upload"]:::done
        end
        subgraph 20_improvements_Step 29 — Step 6_4 Receipt OCR — tests["Step 29 — Step 6.4 Receipt OCR — tests"]
            20_improvements__step_29_1["Step 6.4 Receipt OCR — tests"]:::done
        end
        subgraph 20_improvements_Step 30 — Step 7_1 Multi_account — account registry["Step 30 — Step 7.1 Multi-account — account registry"]
            20_improvements__step_30_1["Step 7.1 Multi-account — account registr"]:::done
        end
        subgraph 20_improvements_Step 31 — Step 7_2 Multi_account — generalize hardcodes["Step 31 — Step 7.2 Multi-account — generalize hardcodes"]
            20_improvements__step_31_1["Step 7.2 Multi-account — generalize hard"]:::pending
        end
        subgraph 20_improvements_Step 32 — Step 7_3 Multi_account — per_account import dispatcher["Step 32 — Step 7.3 Multi-account — per-account import dispatcher"]
            20_improvements__step_32_1["Step 7.3 Multi-account — per-account imp"]:::pending
        end
        subgraph 20_improvements_Step 33 — Step 7_4 Multi_account — tests["Step 33 — Step 7.4 Multi-account — tests"]
            20_improvements__step_33_1["Step 7.4 Multi-account — tests"]:::done
        end
        subgraph 20_improvements_Step 34 — Step 8_1 Anomaly detection — compute module["Step 34 — Step 8.1 Anomaly detection — compute module"]
            20_improvements__step_34_1["Step 8.1 Anomaly detection — compute mod"]:::done
        end
        subgraph 20_improvements_Step 35 — Step 8_2 Anomaly detection — CLI surface["Step 35 — Step 8.2 Anomaly detection — CLI surface"]
            20_improvements__step_35_1["Step 8.2 Anomaly detection — CLI surface"]:::pending
        end
        subgraph 20_improvements_Step 36 — Step 8_3 Anomaly detection — web banner["Step 36 — Step 8.3 Anomaly detection — web banner"]
            20_improvements__step_36_1["Step 8.3 Anomaly detection — web banner"]:::pending
        end
        subgraph 20_improvements_Step 37 — Step 8_4 Anomaly detection — tests["Step 37 — Step 8.4 Anomaly detection — tests"]
            20_improvements__step_37_1["Step 8.4 Anomaly detection — tests"]:::pending
        end
        subgraph 20_improvements_Step 38 — Step 9_1 Tax export — compute module["Step 38 — Step 9.1 Tax export — compute module"]
            20_improvements__step_38_1["Step 9.1 Tax export — compute module"]:::pending
        end
        subgraph 20_improvements_Step 39 — Step 9_2 Tax export — renderers["Step 39 — Step 9.2 Tax export — renderers"]
            20_improvements__step_39_1["Step 9.2 Tax export — renderers"]:::pending
        end
        subgraph 20_improvements_Step 40 — Step 9_3 Tax export — CLI subcommand["Step 40 — Step 9.3 Tax export — CLI subcommand"]
            20_improvements__step_40_1["Step 9.3 Tax export — CLI subcommand"]:::done
        end
        subgraph 20_improvements_Step 41 — Step 9_4 Tax export — tests["Step 41 — Step 9.4 Tax export — tests"]
            20_improvements__step_41_1["Step 9.4 Tax export — tests"]:::done
        end
        subgraph 20_improvements_Step 42 — Step 10_1 TUI harness — curses pty harness["Step 42 — Step 10.1 TUI harness — curses pty harness"]
            20_improvements__step_42_1["Step 10.1 TUI harness — curses pty harne"]:::done
        end
        subgraph 20_improvements_Step 43 — Step 10_2 TUI harness — smoke tests for each large TUI["Step 43 — Step 10.2 TUI harness — smoke tests for each large TUI"]
            20_improvements__step_43_1["Step 10.2 TUI harness — smoke tests for "]:::pending
        end
        subgraph 20_improvements_Step 44 — Step 10_3 TUI harness — CI marker["Step 44 — Step 10.3 TUI harness — CI marker"]
            20_improvements__step_44_1["Step 10.3 TUI harness — CI marker"]:::pending
        end
        subgraph 20_improvements_Step 45 — Step 10_4 TUI harness — tests_of_the_tests["Step 45 — Step 10.4 TUI harness — tests-of-the-tests"]
            20_improvements__step_45_1["Step 10.4 TUI harness — tests-of-the-tes"]:::pending
        end
        subgraph 20_improvements_Step 46 — Step 11_1 Cleanup — inventory["Step 46 — Step 11.1 Cleanup — inventory"]
            20_improvements__step_46_1["Step 11.1 Cleanup — inventory"]:::pending
        end
        subgraph 20_improvements_Step 47 — Step 11_2 Cleanup — dead_code removal["Step 47 — Step 11.2 Cleanup — dead-code removal"]
            20_improvements__step_47_1["Step 11.2 Cleanup — dead-code removal"]:::pending
        end
        subgraph 20_improvements_Step 48 — Step 11_3 Cleanup — de_duplication["Step 48 — Step 11.3 Cleanup — de-duplication"]
            20_improvements__step_48_1["Step 11.3 Cleanup — de-duplication"]:::pending
        end
        subgraph 20_improvements_Step 49 — Step 11_4 Cleanup — module simplification["Step 49 — Step 11.4 Cleanup — module simplification"]
            20_improvements__step_49_1["Step 11.4 Cleanup — module simplificatio"]:::pending
        end
        subgraph 20_improvements_Step 50 — Step 11_5 Cleanup — final test sweep["Step 50 — Step 11.5 Cleanup — final test sweep"]
            20_improvements__step_50_1["Step 11.5 Cleanup — final test sweep"]:::pending
        end
        subgraph 20_improvements_Step 51 — Step 12_1 Audit — disciplines pass["Step 51 — Step 12.1 Audit — disciplines pass"]
            20_improvements__step_51_1["Step 12.1 Audit — disciplines pass"]:::pending
        end
        subgraph 20_improvements_Step 52 — Step 12_2 Audit — follow_up plan generation["Step 52 — Step 12.2 Audit — follow-up plan generation"]
            20_improvements__step_52_1["Step 12.2 Audit — follow-up plan generat"]:::pending
        end
        subgraph 20_improvements_Step 53 — Step 12_3 Audit — supply_chain check["Step 53 — Step 12.3 Audit — supply-chain check"]
            20_improvements__step_53_1["Step 12.3 Audit — supply-chain check"]:::pending
        end
        subgraph 20_improvements_Step 54 — Step 12_4 Audit — verification["Step 54 — Step 12.4 Audit — verification"]
            20_improvements__step_54_1["Step 12.4 Audit — verification"]:::pending
        end
    end
    20_improvements__step_1_1 --> 20_improvements__step_5_1
    20_improvements__step_2_1 --> 20_improvements__step_9_1
    20_improvements__step_3_1 --> 20_improvements__step_14_1
    20_improvements__step_3_1 --> 20_improvements__step_15_1
    20_improvements__step_4_1 --> 20_improvements__step_18_1
    20_improvements__step_5_1 --> 20_improvements__step_22_1
    20_improvements__step_6_1 --> 20_improvements__step_27_1
    20_improvements__step_7_1 --> 20_improvements__step_31_1
    20_improvements__step_7_1 --> 20_improvements__step_32_1
    20_improvements__step_8_1 --> 20_improvements__step_35_1
    20_improvements__step_8_1 --> 20_improvements__step_36_1
    20_improvements__step_9_1 --> 20_improvements__step_39_1
    20_improvements__step_10_1 --> 20_improvements__step_43_1
    20_improvements__step_10_1 --> 20_improvements__step_44_1
    20_improvements__step_11_1 --> 20_improvements__step_47_1
    20_improvements__step_11_1 --> 20_improvements__step_48_1
    20_improvements__step_11_1 --> 20_improvements__step_49_1
    20_improvements__step_12_1 --> 20_improvements__step_52_1
    20_improvements__step_12_1 --> 20_improvements__step_53_1
```

## Gantt Chart

```mermaid
gantt
    title Architecture Review — Organization Ledger Timeline
    dateFormat s
    axisFormat %H:%M

    section Step 1 — Step 0.1 Foundation — feature-flag config
    Step 0.1 Foundation — feature-  :crit, 20_improvements__step_1_1, 60s
    section Step 2 — Step 0.2 Foundation — atomic-write + state helpers
    Step 0.2 Foundation — atomic-w  :done, 20_improvements__step_2_1, 319s
    section Step 3 — Step 0.3 Foundation — checkpoint test sweep
    Step 0.3 Foundation — checkpoi  :done, 20_improvements__step_3_1, 70s
    section Step 4 — Step 1.1 Auto-reconcile — policy module
    Step 1.1 Auto-reconcile — poli  :done, 20_improvements__step_4_1, 343s
    section Step 5 — Step 1.2 Auto-reconcile — pipeline integration
    Step 1.2 Auto-reconcile — pipe  : 20_improvements__step_5_1, after 20_improvements__step_1_1, 60s
    section Step 6 — Step 1.3 Auto-reconcile — review-screen integration
    Step 1.3 Auto-reconcile — revi  :crit, 20_improvements__step_6_1, 60s
    section Step 7 — Step 1.4 Auto-reconcile — tests
    Step 1.4 Auto-reconcile — test  :done, 20_improvements__step_7_1, 154s
    section Step 8 — Step 2.1 Templates — template store
    Step 2.1 Templates — template   :crit, 20_improvements__step_8_1, 60s
    section Step 9 — Step 2.2 Templates — CLI surface
    Step 2.2 Templates — CLI surfa  :crit, 20_improvements__step_9_1, after 20_improvements__step_2_1, 60s
    section Step 10 — Step 2.3 Templates — TUI integration
    Step 2.3 Templates — TUI integ  :crit, 20_improvements__step_10_1, 60s
    section Step 11 — Step 2.4 Templates — web integration
    Step 2.4 Templates — web integ  :crit, 20_improvements__step_11_1, 60s
    section Step 12 — Step 2.5 Templates — tests
    Step 2.5 Templates — tests  :crit, 20_improvements__step_12_1, 60s
    section Step 13 — Step 3.1 Burn-down — compute module
    Step 3.1 Burn-down — compute m  : 20_improvements__step_13_1, 60s
    section Step 14 — Step 3.2 Burn-down — CLI report
    Step 3.2 Burn-down — CLI repor  :done, 20_improvements__step_14_1, after 20_improvements__step_3_1, 394s
    section Step 15 — Step 3.3 Burn-down — web dashboard
    Step 3.3 Burn-down — web dashb  : 20_improvements__step_15_1, after 20_improvements__step_3_1, 60s
    section Step 16 — Step 3.4 Burn-down — tests
    Step 3.4 Burn-down — tests  : 20_improvements__step_16_1, 60s
    section Step 17 — Step 4.1 Embeddings — cache
    Step 4.1 Embeddings — cache  :done, 20_improvements__step_17_1, 64s
    section Step 18 — Step 4.2 Embeddings — categorizer integration
    Step 4.2 Embeddings — categori  : 20_improvements__step_18_1, after 20_improvements__step_4_1, 60s
    section Step 19 — Step 4.3 Embeddings — recategorize plumbing
    Step 4.3 Embeddings — recatego  :done, 20_improvements__step_19_1, 56s
    section Step 20 — Step 4.4 Embeddings — tests
    Step 4.4 Embeddings — tests  : 20_improvements__step_20_1, 60s
    section Step 21 — Step 5.1 PWA — manifest + icons
    Step 5.1 PWA — manifest + icon  :done, 20_improvements__step_21_1, 138s
    section Step 22 — Step 5.2 PWA — service worker
    Step 5.2 PWA — service worker  : 20_improvements__step_22_1, after 20_improvements__step_5_1, 60s
    section Step 23 — Step 5.3 PWA — server wiring
    Step 5.3 PWA — server wiring  : 20_improvements__step_23_1, 60s
    section Step 24 — Step 5.4 PWA — offline conflict resolution
    Step 5.4 PWA — offline conflic  :done, 20_improvements__step_24_1, 72s
    section Step 25 — Step 5.5 PWA — tests
    Step 5.5 PWA — tests  : 20_improvements__step_25_1, 60s
    section Step 26 — Step 6.1 Receipt OCR — OCR module
    Step 6.1 Receipt OCR — OCR mod  :done, 20_improvements__step_26_1, 81s
    section Step 27 — Step 6.2 Receipt OCR — CLI subcommand
    Step 6.2 Receipt OCR — CLI sub  : 20_improvements__step_27_1, after 20_improvements__step_6_1, 60s
    section Step 28 — Step 6.3 Receipt OCR — web upload
    Step 6.3 Receipt OCR — web upl  :done, 20_improvements__step_28_1, 555s
    section Step 29 — Step 6.4 Receipt OCR — tests
    Step 6.4 Receipt OCR — tests  :done, 20_improvements__step_29_1, 173s
    section Step 30 — Step 7.1 Multi-account — account registry
    Step 7.1 Multi-account — accou  :done, 20_improvements__step_30_1, 357s
    section Step 31 — Step 7.2 Multi-account — generalize hardcodes
    Step 7.2 Multi-account — gener  : 20_improvements__step_31_1, after 20_improvements__step_7_1, 60s
    section Step 32 — Step 7.3 Multi-account — per-account import dispatcher
    Step 7.3 Multi-account — per-a  : 20_improvements__step_32_1, after 20_improvements__step_7_1, 60s
    section Step 33 — Step 7.4 Multi-account — tests
    Step 7.4 Multi-account — tests  :done, 20_improvements__step_33_1, 282s
    section Step 34 — Step 8.1 Anomaly detection — compute module
    Step 8.1 Anomaly detection — c  :done, 20_improvements__step_34_1, 231s
    section Step 35 — Step 8.2 Anomaly detection — CLI surface
    Step 8.2 Anomaly detection — C  : 20_improvements__step_35_1, after 20_improvements__step_8_1, 60s
    section Step 36 — Step 8.3 Anomaly detection — web banner
    Step 8.3 Anomaly detection — w  : 20_improvements__step_36_1, after 20_improvements__step_8_1, 60s
    section Step 37 — Step 8.4 Anomaly detection — tests
    Step 8.4 Anomaly detection — t  : 20_improvements__step_37_1, 60s
    section Step 38 — Step 9.1 Tax export — compute module
    Step 9.1 Tax export — compute   : 20_improvements__step_38_1, 60s
    section Step 39 — Step 9.2 Tax export — renderers
    Step 9.2 Tax export — renderer  : 20_improvements__step_39_1, after 20_improvements__step_9_1, 60s
    section Step 40 — Step 9.3 Tax export — CLI subcommand
    Step 9.3 Tax export — CLI subc  :done, 20_improvements__step_40_1, 98s
    section Step 41 — Step 9.4 Tax export — tests
    Step 9.4 Tax export — tests  :done, 20_improvements__step_41_1, 42s
    section Step 42 — Step 10.1 TUI harness — curses pty harness
    Step 10.1 TUI harness — curses  :done, 20_improvements__step_42_1, 74s
    section Step 43 — Step 10.2 TUI harness — smoke tests for each large TUI
    Step 10.2 TUI harness — smoke   : 20_improvements__step_43_1, after 20_improvements__step_10_1, 60s
    section Step 44 — Step 10.3 TUI harness — CI marker
    Step 10.3 TUI harness — CI mar  : 20_improvements__step_44_1, after 20_improvements__step_10_1, 60s
    section Step 45 — Step 10.4 TUI harness — tests-of-the-tests
    Step 10.4 TUI harness — tests-  : 20_improvements__step_45_1, 60s
    section Step 46 — Step 11.1 Cleanup — inventory
    Step 11.1 Cleanup — inventory  : 20_improvements__step_46_1, 60s
    section Step 47 — Step 11.2 Cleanup — dead-code removal
    Step 11.2 Cleanup — dead-code   : 20_improvements__step_47_1, after 20_improvements__step_11_1, 60s
    section Step 48 — Step 11.3 Cleanup — de-duplication
    Step 11.3 Cleanup — de-duplica  : 20_improvements__step_48_1, after 20_improvements__step_11_1, 60s
    section Step 49 — Step 11.4 Cleanup — module simplification
    Step 11.4 Cleanup — module sim  : 20_improvements__step_49_1, after 20_improvements__step_11_1, 60s
    section Step 50 — Step 11.5 Cleanup — final test sweep
    Step 11.5 Cleanup — final test  : 20_improvements__step_50_1, 60s
    section Step 51 — Step 12.1 Audit — disciplines pass
    Step 12.1 Audit — disciplines   : 20_improvements__step_51_1, 60s
    section Step 52 — Step 12.2 Audit — follow-up plan generation
    Step 12.2 Audit — follow-up pl  : 20_improvements__step_52_1, after 20_improvements__step_12_1, 60s
    section Step 53 — Step 12.3 Audit — supply-chain check
    Step 12.3 Audit — supply-chain  : 20_improvements__step_53_1, after 20_improvements__step_12_1, 60s
    section Step 54 — Step 12.4 Audit — verification
    Step 12.4 Audit — verification  : 20_improvements__step_54_1, 60s
```

## Statistics

- **Tasks:** 18/54 completed (0 running, 7 failed)
- **Tokens:** prompt: 0  completion: 0  total: 0
- **Attempts:** 63 total, 45 errors
- **Time:** 7496s elapsed

**Per-backend:**

| Backend | Attempts | Tokens | Time |
|---------|----------|--------|------|
| crush | 63 | 0 | 7496s |
