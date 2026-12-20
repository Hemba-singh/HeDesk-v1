# HeDesk Hospital — Enterprise UX Case Study (simple, easy, fast)

Date: 2026-12-20. Rule: patient first, action second, module last.
GHIMS screenshots were reference only — nothing copied. BoardUI style kept.

## What the research says

1. **One workspace, no context switching.** Front-desk case study: staff
   switched 4 tools/patient losing ~60s each; unified workspace + role views
   + keyboard-first gave 40% faster scheduling, 72% fewer double bookings.
   https://works-gamma-two.vercel.app/case-study-healthcare.html
2. **Single source of truth kills leakage/wait.** 120-bed Karnataka hospital:
   3 disconnected systems added 12–18 min/registration; unified HIS cut
   billing wait 42→<8 min, OPD throughput +34%, leakage to zero.
   https://www.goolkai.com/case-studies/hospital-workflow-digitization
3. **Fewer steps, role dashboards, real-time sync.** Siloam redesign:
   −40% admin workload, −30% patient processing time, 92% staff usability,
   −50% onboarding. https://digi-can.com/case-study-siloam-hospital/
4. **Clicks = errors.** Multi-center EHR study (Epic/Cerner): 9× time and
   8× click difference for same tasks; error rates up to 30–50% on some.
   Implementation quality matters as much as vendor design.
   https://pubmed.ncbi.nlm.nih.gov/29982549/
5. **India front desk reality.** Search by mobile first, short registration
   (name/age/gender/mobile), token per doctor, walk-in+appointment one
   queue, running IPD bill, deposit alerts, offline/print fallback.
   https://ascendrix.in/blog/develop-hospital-management-system
   https://mindomatter.in/blog/hospital-management-software-guide

## HeDesk already had (verified tonight)
One Patient tab (New/Find/History), patient carried everywhere (no
re-search), What-next action screen, OPD→IPD admit, Emergency from patient,
separate billing counters, RBAC hiding + backend enforcement, BoardUI,
necessary-first sidebar, one Dashboard.

## Applied in this change
- **Ctrl/Cmd+K patient search** from any hospital screen (name/phone/UHID/
  ABHA), Esc closes, no-result → one tap Register new.
- **Alt+1..5** jumps: Dashboard / Patient / OPD / Billing / Emergency.
- **Recent patients** chips (last 6, local) — one tap back, no re-search.
- **Flow stepper** when a patient is selected:
  Patient → OPD/Emergency → Lab·Pharmacy → Admit/Billing → Done.

## Next (not in this change, in order)
1. Wait-time + urgency colour on token queue; doctor-wise queue display.
2. Order sets / templates for top 20 lab+Rx combos (few, used — not 340).
3. Running-bill + low-deposit alert on IPD; discharge checklist one screen.
4. Offline registration/token print fallback for power/internet drops.
5. Measure: registration seconds, clicks/patient, billing wait — weekly.
   Target: registration <60s, billing <8 min, zero re-entry.
