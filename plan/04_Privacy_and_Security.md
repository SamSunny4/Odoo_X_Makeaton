# FirstGear | ID storage, retention and security

**Pune, Maharashtra, India · Research checked 19 December 2026**  
These are engineering decisions for a local demonstration and a list of issues to verify before live use. The real school's licence category, tax registration and legal duties affect the answer.

## 1. Are we storing government IDs?

**No, for this demo.** Store internal database keys and simulated checkboxes for ID, address proof and photo. Keep the simulated checker's account and time. Licence issue date, test date and result are enough for the reminder feature. There is no document upload, scan, Aadhaar number, licence number, QR payload, biometric, photograph or signature.

This keeps the project aligned with the enhanced brief. It leaves the original requirement for document collection and signed forms open. Make that clear to judges. A checked box shows staff workflow. It proves neither identity nor statutory compliance.

| Data | Demo handling | Proposed demo retention |
|---|---|---|
| Real government ID numbers, scans, payment secrets or biometrics | No dedicated fields, upload routes or sample copies. Never paste into coding assistants. | Never collect |
| Names, phone, pickup, skill notes, callback status, licence dates and checkboxes | Fictional adult learners. Use sample names, dummy phone tokens such as `0000000001` and invented pickup points. | Through judging, then remove within 24 hours |
| Fees | Amount, date and method only. No card number, CVV, bank account, UPI address, PIN or OTP. | Same cleanup |
| Demo users, sessions, logs and local screenshots | Local only. No shared credentials in Git. Keep logs free of submitted values. | Same cleanup for disposable copies |
| Source, tests and seed definitions | Only invented fixtures and code, no live data or credentials | Keep for reproducibility |

**Who removes it?** The developer stops all demo servers after judging, checks the main and three agent directories, and removes only disposable demo databases, SQLite sidecars, temporary credentials, logs and screenshots. Check for copies in sync or backup locations. Confirm a clean restart requires reseeding. The 24-hour window is a proposed manual housekeeping rule. It is not an automatic expiry or a legal period for real records.

If real information is entered by mistake, stop the demonstration and restrict access. Identify exposed copies, keep necessary incident evidence and get the responsible person to assess containment, deletion and reporting. Do not send samples to a model for troubleshooting.

## 2. Can a real school retain ID information?

**Yes, for specific records when authorised or required.** The type of ID and the purpose matter.

- **Driving school registers.** For a school covered by [Central Motor Vehicles Rules, Rule 27](https://morth.gov.in/sites/default/files/CMVR-chapter2.pdf#page=15), the school maintains an annual enrolment register and trainee driving-hour records. [Form 14](https://parivahan.gov.in/sites/default/files/DownloadForm/cmvr/FORM-14.pdf) includes a photograph, learner's licence number and expiry, driving licence details and other particulars. [Form 15](https://parivahan.gov.in/sites/default/files/DownloadForm/cmvr/FORM-15.pdf) records actual driving times and signatures. These prescribed fields do not by themselves establish a need to keep full copies of every proof. Keep the school's existing official register in use until a replacement has been approved.
- **Aadhaar.** [Aadhaar Act section 8A](https://www.indiacode.nic.in/indiacode/bitstream/123456789/2160/1/engaadhaar.pdf#page=9) prohibits an offline verification-seeking entity from collecting, using or storing Aadhaar numbers or biometric information and specifies consent and disclosure duties. Do not treat consent as permission to keep full Aadhaar numbers. FirstGear should offer a non-Aadhaar route and leave Aadhaar verification out of this system.
- **Other proofs.** Before collecting any copy, record the specific purpose, applicable legal authority, necessary fields, recipients and disposal trigger. Prefer the minimum record of a check where sufficient. A document required by an RTO for an application does not automatically need a second copy in the school's software.

## 3. How long for real data?

| Record class | Production decision |
|---|---|
| Form 14 and 15 records | Annual describes the register's organisation. I could not verify a fixed destruction period in Rule 27 or the [Maharashtra transport guidance](https://transport.maharashtra.gov.in/Site/Upload/GR/ISSUE_OF_DRIVING_LICENSES.pdf#page=38). Confirm the period, accepted format and inspection requirements with the Pune licensing authority before migrating or deleting records. |
| Unconverted leads and everyday pickup information | Proposed operational limits are 30 days after last enquiry activity and removal from instructor views after the assignment ends. Close active access then. Apply applicable retention obligations and holds before erasure. |
| GST records, if applicable | For registered persons covered by [CGST Act section 36](https://www.indiacode.nic.in/bitstream/123456789/15689/5/A2017-12.pdf#page=42), retain covered accounts for 72 months from the annual return due date for the relevant year. Proceedings or investigations can extend this. This covers required tax records, not every learner document. |
| Security logs | Check whether the entity falls under the [CERT-In directions](https://www.cert-in.org.in/PDF/CERT-In_Directions_70B_28.04.2022.pdf). Covered entities must keep ICT logs securely for a rolling 180 days in India and report specified incidents within six hours of noticing them or being informed. Longer applicable retention requirements still matter. |
| Digital personal data and processing logs under the upcoming rules | [DPDP Rules 2025, Rule 8(3)](https://egazette.gov.in/WriteReadData/2025/267650.pdf?v=20261004194315#page=27) specifies at least one year from processing for the relevant personal data, traffic data and logs for Seventh Schedule purposes. It directs erasure afterward subject to required further retention. Map this obligation before enabling deletion jobs. |

**Timing matters.** The [DPDP commencement notification](https://egazette.gov.in/WriteReadData/2025/267647.pdf?v=20261203121818#page=2) and [Rule 1](https://egazette.gov.in/WriteReadData/2025/267650.pdf?v=20261014102521#page=24) phase in the principal operational duties, including Rule 8, in **May 2027**. As of the research date they have not all commenced. Check [MeitY's current rules and corrigendum](https://www.meity.gov.in/documents/act-and-policies/enforcement-timeline-for-the-dpdp-act-2025-gDOxUjMtQWa) and the [DPDP Act, sections 8–9](https://www.indiacode.nic.in/bitstream/123456789/22037/1/a2023-22.pdf#page=11) before launch. In the interim, assess the [IT Act security and sensitive-data rules](https://lsg.urban.rajasthan.gov.in/content/dam/raj/udh/ulbs/jodhpur%20division/sumerpur/pdf/IT-Reasonable-Security-Practices-Rules-2011.pdf) where applicable.

For a live system, separate active access from restricted retention. Record a purpose, accountable owner, access group, expiry trigger and hold status per class. Include processors and backups in the disposal process. Never implement a universal 24-hour, 30-day or one-year purge.

## 4. Security the agents must implement in the 20 hours

| Actor | Allowed | Must fail |
|---|---|---|
| Visitor | View course details and submit a synthetic enquiry | Read, search or edit records |
| Learner | Read own schedule, progress and balance | Access another record by substituting its ID, edit fees or mark completion |
| Instructor | View own assignments, needed pickup details and relevant progress. Report assigned vehicle problems and complete own lessons. | View bills or document status, browse unrelated learners or change another instructor's lesson |
| Office admin | Operate one school's intake, board, checklist and charges | Bypass validation through an alternate edit route |

- **A** · Localhost only, explicit allowed hosts, ignored secrets, Django password hashing and sessions, CSRF, POST logout, autoescaping, no production credentials, no public tunnels. Keep SQLite out of static files and Git. SQLite is a local file, with no automatic encryption at rest in this design. Use a protected laptop account and disk encryption.
- **B and C** · Scope every lookup before returning data. Allowlist editable fields, reject file submissions, use server-side role checks and protect each write. Keep operational notes short and prohibit IDs in text. Reject obvious ID-like strings in free text. A pattern check alone cannot prevent all accidental disclosure. Use fictional values throughout.
- **All** · Use generic rejection messages. No request bodies, document values, passwords, pickup locations or tokens in logs or agent chats. Keep phone searches out of URLs. Test denied reads and writes as well as successful ones. Follow [OWASP authorisation](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) and [logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).

## 5. Before any real learner data

Get the register and retention schedule reviewed locally. Define privacy notices, lawful use, grievance and correction procedures, and safeguards for minors before admitting them. Require individual staff accounts, MFA for privileged access, login throttling, HTTPS and secure cookies. Use an appropriate production database with tested concurrency controls, encrypted storage and backups, separate keys, restricted document access, audited exports and tested recovery. Verify incident response and processor arrangements. Apply the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/). These are separate launch requirements beyond the 20-hour demo.
