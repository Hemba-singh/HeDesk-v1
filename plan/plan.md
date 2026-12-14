# HeDesk Control Panel — a separate, hardened platform admin at adm.hedesk.help

A dedicated control panel for the people who run HeDesk, reachable only at adm.hedesk.help and separate from the clinic app.
It covers clinics, plans, payments and subscription refunds, per-clinic feature switches, and a searchable record of every admin action.

## Who it's for

Platform staff only — the HeDesk owner and anyone trusted to change a clinic's plan, issue a refund, or switch a module on or off. Clinic admins and clinic staff keep using the normal app at hedesk.help and have no access to this panel; nothing about their day changes.

## Core features and experience

**Its own front door.** adm.hedesk.help serves nothing but the control panel: its own sign-in screen, its own session, and no trace of the clinic app. The clinic app at hedesk.help no longer shows platform admin screens at all. The panel's screens and data refuse to answer on any other address, so the same admin links simply do not exist on the public site. Signing in to the clinic app does not sign anyone in here, and vice versa.

**Tighter access.** Admin sessions end after 30 minutes of inactivity, with a warning shortly before, and expire fully after a longer hard limit regardless of activity. Repeated failed sign-ins slow down and then temporarily lock the account, and every attempt — successful or not — is recorded with time and network address. An admin can see their active sessions and end them all from any device, which is the fastest response if a laptop is lost.

**Business dashboard.** The opening screen answers "how is HeDesk doing": active, trial and expired clinics, revenue collected this month against last, trials expiring in the next 7 days, new signups, refunds issued, and payments that failed. Each number is clickable and opens the matching list.

**Clinics and money.** One searchable list of every clinic — by name, owner email or phone — with plan, expiry, staff count, patients, last activity and payment health. Opening a clinic shows a single page with everything about it: profile and contact, its staff, usage, full payment history, feature switches, internal notes, and the actions — change plan, extend the trial by a chosen number of days, mark as paid manually (for a bank transfer or cash), suspend, and restore. Suspending immediately blocks the clinic's staff from signing in and shows them a message explaining why, without touching any of their data.

**Subscription refunds.** Any recorded subscription payment can be refunded in full or in part. A refund asks for the amount and a reason, warns that it cannot be undone, and then sends the money back through the payment gateway. The refund shows as pending until the gateway confirms it, then flips to completed — or to failed, with the gateway's reason attached. A repeated click can never refund twice. The clinic's plan is not changed automatically by a refund; cancelling or shortening the plan stays a separate, deliberate decision so a goodwill refund does not accidentally cut off a paying clinic. All refunds appear in one list with status, amount, reason and who issued them, and can be exported.

**Feature switches per clinic.** Pharmacy, WhatsApp messaging, document templates, the public microsite, and the patient app can each be turned on or off for one clinic, overriding what its plan would normally allow. This lets a clinic trial a paid module, or lets a module be switched off for a clinic causing trouble, without inventing a new plan. A clinic sees the effect immediately; switched-off modules disappear from its menu rather than failing when used.

**Activity log and alerts.** Every action taken in the panel — sign-in, plan change, refund, manual payment, suspension, feature switch, note — is written to a log that cannot be edited, showing who, what, which clinic, when and from where. The log is searchable and filterable by admin, clinic, action type and date, and exportable. Refunds, suspensions and plan downgrades also send an email alert to the platform owner the moment they happen, so an unexpected action is noticed in minutes rather than at month end.

**Smaller things that make it usable day to day:** one search box that finds a clinic from a staff member's email or a phone number; a trials-expiring worklist so nobody has to remember to chase them; CSV export of clinics, payments and refunds for accounting; and a read-only "what this clinic sees" summary of their plan limits and current usage, so a support question can be answered without guessing.

## User flow

1. A DNS record for adm.hedesk.help is pointed at the app, and the subdomain is registered with the hosting platform — a one-time step requiring access to the hedesk.help domain.
2. An admin opens adm.hedesk.help and signs in. Only platform staff accounts are accepted; a clinic account is refused even with the correct password.
3. The dashboard opens. A number looks wrong — refunds this month are higher than expected — so it is clicked, opening the refund list, and from there the clinic in question.
4. The clinic page shows the payment, who refunded it, when, and the reason. A note is added for the record.
5. Elsewhere, a clinic on trial asks for more time: its page is opened, the trial extended by 14 days, and pharmacy switched on so they can evaluate it. Both actions land in the activity log, and the clinic sees the change on its next screen load.
6. A clinic asks for a refund after a double charge: the duplicate payment is found in its payment history, refunded in full with the reason recorded, and the money is returned by the gateway. The owner gets an email alert, and the refund tracks from pending to completed on its own.
7. The admin steps away; after 30 minutes the session ends and sign-in is required again.

## UI/UX feel

Deliberately different from the clinic app, so there is never a doubt about which system is open: a dark, dense, console-like interface built for scanning and acting fast, not for patient-facing warmth. Data-first screens — real tables with sorting, filtering and keyboard-friendly search, rather than decorative cards. Money is always shown in rupees with the date and payer next to it. Destructive actions (refund, suspend, downgrade) are visually separated, always require a typed reason, and confirm what will happen in plain words before they run. Status is carried by small, consistent labels — active, trial, expiring, suspended, refunded, failed — used identically on every screen.

## Implementation phases

**Phase 1 — MVP (built now)**
Separate panel served only at adm.hedesk.help, with its own sign-in, 30-minute idle timeout, hard session limit, failed-attempt lockout and session revocation. Platform admin screens removed from the clinic app. Business dashboard. Clinic list with search and filters, and a full clinic page with plan change, trial extension, manual payment, suspend and restore. Payment history and subscription refunds (full and partial, with reason, duplicate-proof, gateway-confirmed). Per-clinic feature switches for pharmacy, WhatsApp, templates, microsite and patient app. Activity log with search and export, plus email alerts on refunds, suspensions and downgrades. CSV exports and the trials-expiring worklist.

**Phase 2 — later**
Opening a clinic as its admin to reproduce a problem, with every such session recorded and visible to the clinic. Staff account administration across clinics — password resets, lock and unlock, role changes. Editable plans and prices, including discounts and coupons. Announcement banners broadcast to all clinics or a selected set. Two-step sign-in with an authenticator code for admins.

**Phase 3 — later**
Separate admin roles, for example support staff who can read and reset but not refund. Automatic follow-up on failed payments with reminder emails and retries. Anomaly alerts — unusual refund volume, a clinic's usage spiking, repeated failed sign-ins. Monitoring of payment and messaging integrations with a health history. Data retention tools: export or permanently delete a clinic's data on request, with proof of deletion.

## Assumptions

- The panel runs as part of the existing application, served on the extra address. It shares one database with the clinic app, so changes take effect instantly and nothing needs syncing. It is not a second, separately published application.
- Pointing adm.hedesk.help at the app requires one DNS record on the hedesk.help domain and registering the subdomain with the hosting platform. That step needs domain access, so the panel will also work on the existing preview address until the DNS record exists.
- Refunds go back through the original payment gateway to the original payment method; the gateway decides how long the money takes to reach the clinic's account, typically a few working days, and the panel reflects its status rather than promising a date.
- Subscription payments collected through the gateway can be refunded from the panel. Payments recorded manually (bank transfer, cash) have no gateway reference, so for those the panel records the refund for the books and the money is moved outside the app — clearly labelled as such.
- A refund never changes a clinic's plan or access by itself, and suspending a clinic never deletes data.
- Only platform staff accounts can use the panel; clinic admins continue to manage their own clinic from the normal app, unchanged.
- Two-step sign-in codes and IP restrictions were not selected, so admin protection in the MVP rests on the separate address, shorter sessions, lockout after repeated failures, session revocation and full action logging. Two-step sign-in is available in Phase 2 if wanted.
- Email alerts go to the platform owner's address already configured for the app's outgoing email; additional recipients can be added in the panel.
- Clinic-side patient refunds (refunding a patient's bill inside a clinic) are out of scope here, as chosen.
