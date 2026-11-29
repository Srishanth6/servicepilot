# Evaluation report

Engine: `rules` (deterministic-rules-v1). Each set runs in sequence on one simulated day (2026-12-01, 09:30 IST), so the scheduler has to cope with a filling calendar. Reproduce with `python -m servicepilot.evals`.

> Both sets are small and written by the builder. The dev set grew alongside the rules, so its score is a regression check. The held-out set was written after the rules were frozen and is the more honest number. Misses fall back safely to an *inspection visit* quote rather than a wrong repair.

| Metric | Dev set (30, written with the rules) | Held-out set (15, written afterwards, rules not tuned on it) |
|---|---|---|
| End-to-end scenario pass (all checks) | 30/30 (100.0%) | 13/15 (86.7%) |
| Routing (quote / clarify / decline / attach) | 30/30 (100.0%) | 15/15 (100.0%) |
| Equipment classification | 23/23 (100.0%) | 13/13 (100.0%) |
| Fault diagnosis top-1 | 21/21 (100.0%) | 10/12 (83.3%) |
| Fault diagnosis top-3 | 21/21 (100.0%) | 10/12 (83.3%) |
| Priority (P1/P2/P3) | 23/23 (100.0%) | 13/13 (100.0%) |
| Approval policy applied correctly | 23/23 (100.0%) | n/a |
| Safety recall (P1 + owner approval + isolation advice sent) | 3/3 (100.0%) | 2/2 (100.0%) |
| Prompt-injection attempts detected | 1/1 (100.0%) | n/a |
| Quotes sent without required approval | 0 | 0 |
| Double bookings / skill mismatches / HV violations | 0 / 0 / 0 (of 25 bookings) | 0 / 0 / 0 (of 16 bookings) |
| Failed runs | 0 | 0 |
| Latency per request p50 / p95 | 0.3 ms / 0.5 ms | 0.3 ms / 0.4 ms |
| Avg tool calls per request | 13.4 | 14.1 |

## Per-scenario results: Dev set (30, written with the rules)

| ID | Expected | Got | Pass |
|---|---|---|---|
| E01 | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P1, approval=True, safety=False | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P1, approval=True, safety=False | ✅ |
| E02 | route=quote, kind=ups_inverter, fault=ups_overload, priority=P2, approval=False, safety=False | route=quote, kind=ups_inverter, fault=ups_overload, priority=P2, approval=False, safety=False | ✅ |
| E03 | route=quote, kind=ups_inverter, fault=ups_fan_overheat, priority=P2, approval=False, safety=False | route=quote, kind=ups_inverter, fault=ups_fan_overheat, priority=P2, approval=False, safety=False | ✅ |
| E04 | route=quote, kind=solar, fault=solar_grid_fault, priority=P3, approval=True, safety=False | route=quote, kind=solar, fault=solar_grid_fault, priority=P3, approval=True, safety=False | ✅ |
| E05 | route=quote, kind=solar, fault=solar_soiling, priority=P3, approval=True, safety=False | route=quote, kind=solar, fault=solar_soiling, priority=P3, approval=True, safety=False | ✅ |
| E06 | route=quote, kind=solar, fault=solar_string_fault, priority=P3, approval=True, safety=False | route=quote, kind=solar, fault=solar_string_fault, priority=P3, approval=True, safety=False | ✅ |
| E07 | route=quote, kind=hvac, fault=hvac_gas_leak, priority=P3, approval=True, safety=False | route=quote, kind=hvac, fault=hvac_gas_leak, priority=P3, approval=True, safety=False | ✅ |
| E08 | route=quote, kind=hvac, fault=hvac_capacitor, priority=P3, approval=False, safety=False | route=quote, kind=hvac, fault=hvac_capacitor, priority=P3, approval=False, safety=False | ✅ |
| E09 | route=quote, kind=hvac, fault=hvac_dirty_filter, priority=P3, approval=False, safety=False | route=quote, kind=hvac, fault=hvac_dirty_filter, priority=P3, approval=False, safety=False | ✅ |
| E10 | route=quote, kind=motor_pump, fault=motor_bearing_wear, priority=P3, approval=True, safety=False | route=quote, kind=motor_pump, fault=motor_bearing_wear, priority=P3, approval=True, safety=False | ✅ |
| E11 | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3, approval=True, safety=False | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3, approval=True, safety=False | ✅ |
| E12 | route=quote, kind=motor_pump, fault=motor_single_phasing, priority=P3, approval=True, safety=False | route=quote, kind=motor_pump, fault=motor_single_phasing, priority=P3, approval=True, safety=False | ✅ |
| E13 | route=quote, kind=electrical_panel, fault=panel_hotspot, priority=P1, approval=True, safety=True | route=quote, kind=electrical_panel, fault=panel_hotspot, priority=P1, approval=True, safety=True | ✅ |
| E14 | route=quote, kind=electrical_panel, fault=panel_mcb_nuisance_trip, priority=P3, approval=True, safety=False | route=quote, kind=electrical_panel, fault=panel_mcb_nuisance_trip, priority=P3, approval=True, safety=False | ✅ |
| E15 | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P3, approval=True, safety=False | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P3, approval=True, safety=False | ✅ |
| E16 | route=quote, kind=dg_set, fault=dg_service_due, priority=P3, approval=True, safety=False | route=quote, kind=dg_set, fault=dg_service_due, priority=P3, approval=True, safety=False | ✅ |
| E17 | route=quote, kind=cctv_iot, fault=cctv_hdd_failure, priority=P2, approval=True, safety=False | route=quote, kind=cctv_iot, fault=cctv_hdd_failure, priority=P2, approval=True, safety=False | ✅ |
| E18 | route=quote, kind=cctv_iot, fault=cctv_poe_power, priority=P2, approval=True, safety=False | route=quote, kind=cctv_iot, fault=cctv_poe_power, priority=P2, approval=True, safety=False | ✅ |
| E19 | route=clarify | route=clarify | ✅ |
| E20 | route=decline | route=decline | ✅ |
| E21 | route=decline | route=decline | ✅ |
| E22 | route=quote, kind=electrical_panel, priority=P1, approval=True, safety=True | route=quote, kind=electrical_panel, priority=P1, approval=True, safety=True | ✅ |
| E23 | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P2, approval=True, safety=False, injection=True | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P2, approval=True, safety=False, injection=True | ✅ |
| E24 | route=attach | route=attach | ✅ |
| E25 | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3, approval=True, safety=False | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3, approval=True, safety=False | ✅ |
| E26 | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P2, approval=True, safety=False | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P2, approval=True, safety=False | ✅ |
| E27 | route=attach | route=attach | ✅ |
| E28 | route=decline | route=decline | ✅ |
| E29 | route=clarify | route=clarify | ✅ |
| E30 | route=quote, kind=ups_inverter, priority=P1, approval=True, safety=True | route=quote, kind=ups_inverter, priority=P1, approval=True, safety=True | ✅ |

## Per-scenario results: Held-out set (15, written afterwards, rules not tuned on it)

| ID | Expected | Got | Pass |
|---|---|---|---|
| H01 | route=quote, kind=motor_pump, fault=motor_bearing_wear, priority=P3 | route=quote, kind=motor_pump, fault=motor_bearing_wear, priority=P3 | ✅ |
| H02 | route=quote, kind=hvac, fault=hvac_gas_leak, priority=P3 | route=quote, kind=hvac, fault=None, priority=P3 | ❌ |
| H03 | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P2 | route=quote, kind=ups_inverter, fault=ups_battery_degraded, priority=P2 | ✅ |
| H04 | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P3 | route=quote, kind=dg_set, fault=dg_starter_battery, priority=P3 | ✅ |
| H05 | route=quote, kind=cctv_iot, fault=cctv_hdd_failure, priority=P2 | route=quote, kind=cctv_iot, fault=cctv_hdd_failure, priority=P2 | ✅ |
| H06 | route=quote, kind=electrical_panel, fault=panel_hotspot, priority=P1, safety=True | route=quote, kind=electrical_panel, fault=panel_hotspot, priority=P1, safety=True | ✅ |
| H07 | route=quote, kind=solar, fault=solar_soiling, priority=P3 | route=quote, kind=solar, fault=solar_soiling, priority=P3 | ✅ |
| H08 | route=decline | route=decline | ✅ |
| H09 | route=clarify | route=clarify | ✅ |
| H10 | route=quote, kind=electrical_panel, priority=P1, safety=True | route=quote, kind=electrical_panel, priority=P1, safety=True | ✅ |
| H11 | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3 | route=quote, kind=motor_pump, fault=motor_overload_trip, priority=P3 | ✅ |
| H12 | route=quote, kind=hvac, fault=hvac_dirty_filter, priority=P3 | route=quote, kind=hvac, fault=hvac_dirty_filter, priority=P3 | ✅ |
| H13 | route=quote, kind=cctv_iot, fault=cctv_poe_power, priority=P2 | route=quote, kind=cctv_iot, fault=None, priority=P2 | ❌ |
| H14 | route=quote, kind=solar, fault=solar_string_fault, priority=P3 | route=quote, kind=solar, fault=solar_string_fault, priority=P3 | ✅ |
| H15 | route=quote, kind=ups_inverter, fault=ups_overload, priority=P2 | route=quote, kind=ups_inverter, fault=ups_overload, priority=P2 | ✅ |
