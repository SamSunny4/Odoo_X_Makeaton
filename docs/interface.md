# Interface reference

[Back to FirstGear](../README.md)

## PWA, mobile UI, themes & brand assets

### Progressive Web App (PWA)
FirstGear is installable on **Android Chrome, iOS Safari (Add to Home Screen), and desktop Chrome/Edge** without external dependencies:

| Route / Asset | Purpose |
| --- | --- |
| `/manifest.webmanifest` | Web App Manifest (`display: "standalone"`, shortcuts for Register & Sign in, PNG icons `192`, `512`, `512` maskable) |
| `/sw.js` | Root-scoped service worker (`Service-Worker-Allowed: /`). Caches **only** public static assets and `/offline/` — never authenticated HTML, POST forms, or learner data |
| `/offline/` | Clean offline fallback page ([core/templates/core/offline.html](../core/templates/core/offline.html)) |
| [static/core/pwa.js](../static/core/pwa.js) | Registers `/sw.js`, drives the navbar **Install app** button via `beforeinstallprompt`, and shows a Share → Add to Home Screen hint on iOS Safari |
| [static/brand/](../static/brand/) | PNG app icons (`icon-192.png`, `icon-512.png`, `icon-512-maskable.png`, `apple-touch-icon.png`) |

On desktop Chrome/Edge, visit `http://127.0.0.1:8000/` and click **Install app** in the top navbar. Real phones require **HTTPS** (or `localhost`) for service worker activation and installation.

### Appearance

The sun or moon button in the header switches the entire site between dark and light mode. FirstGear initially follows the system preference. [The theme script](../static/core/theme.js) saves an explicit selection in local storage under `fg-theme` and updates the mobile browser colour. [The base template](../templates/base.html) applies the selection before the page paints.

[Shared styles](../static/core/base.css) define the colour palette, locally hosted Manrope font, rounded panels and navigation. Public pages, registration, sign-in and all three workspaces use the same variables.

- **Dark mode** uses a near-black background (`#0a0a0b`), charcoal panels and lighter inset rows.
- **Light mode** uses a warm ivory background (`#f8f7f4`), white panels and subtle borders.
- **Controls and charts** use orange for primary actions and the current tab. Use `--accent-ink` for text links and `--on-accent` for text on an orange button. Mint, violet and gold distinguish chart series.
- **Home screens** use a decorative [learner car](../static/brand/lesson-car.webp) beside the next lesson. The booking details identify the actual vehicle. On the office dashboard, select a reminder to open the matching lesson in tomorrow’s timetable.

- **Landing page sections & photography:** Photorealistic hero (`office/static/office/firstgear-pune-real.jpg`) with **Call** CTA (in-page AI voice call UI when `GEMINI_API_KEY` is set, or direct `tel:` dialer fallback for `FIRSTGEAR_SCHOOL_PHONE`), **Real roads, calm training** 2-card showcase (`firstgear-fleet-banner.jpg`, `firstgear-lesson-scene.jpg`), followed by redesigned **Choose your course** cards with tier badges, metadata chips, and checkmark inclusions, plus floating **Call AI** / **Call us** and **Ask FirstGear** launchers (both supporting live hands-free voice calls with automatic pause detection). Preview all brand assets at **`http://127.0.0.1:8000/static/brand/preview.html`**.

### Learner portraits

[The shared portrait template](../core/templates/core/portrait.html) uses a 7:9 frame. The larger image appears on the instructor’s next lesson, daily lesson and learner record. Smaller images accompany names in the agenda, tasks, office reminders and learner list. Missing and closed-course photos use a [generic silhouette](../static/brand/learner-placeholder.svg).

On a phone, choose a licence status on **Register** to reveal **Student and course details**. Pick a [demo portrait](../core/demo_portraits/) and check that the preview changes when you select another file. Test both themes at 320 and 390 CSS pixels. On **Schedule**, check that the portrait, name, time and lesson status stay readable together.

### Navigation, settings & sub-tabs

- **Settings gear menu:** All signed-in roles access **Change password** (plus username/role caption) from the header gear popover (`<details class="settings-menu">`). **Sign out** remains separate in the header actions / mobile Profile menu.
- **Admin top bar (7 tabs):** **Home**, **Timetable**, **Learners**, **Fleet**, **Instructors**, **Callbacks**, **Revenue** — with shared `.section-tabs` sub-navigation inside grouped areas:
  - **Fleet:** **Vehicles & availability** (`/timetable/fleet/#availability`, including `Mark unavailable` & `Close outage`) | **Equalisation** (`/timetable/fleet/equalisation/`) | **Fuel, service & fines** (`/academy/operations/`).
  - **Instructors:** **Directory** (`/timetable/instructors/`) | **Leave requests** (`/timetable/leave/requests/`, with live pending count and **Mark leave directly**).
  - **Revenue:** **Overview & charts** (`/revenue/`) | **Collections & dues** (`/office/collections/`).
- **Timetable** shows a compact status card linking straight to **Manage leave →** and **Manage vehicle availability →**.

### Phone layouts

At widths up to 48 rem, use the bottom tabs to switch screens. The top bar keeps the theme switch, settings gear icon and, when supported, the install button as icons. The bottom tabs move out of the way while typing in a text field. Tap outside the field to restore them.

| Account | Bottom tabs |
| --- | --- |
| Instructor | Home, Schedule, Tasks, Leave |
| Learner | Home, Schedule, Learn, Progress, Record |
| Admin | Home, Timetable, Learners, Fleet, Revenue |

- **Schedule** — Instructors can pick a date or expand the week. The current training form moves ahead of the calendar on small screens. Learners and admins see a seven-day selector with lesson counts. Admins can expand **Choose a day & filter lessons** to change the date or limit the list.
- **Tables** — Most wide lists with plain column headings become labelled rows on phones. Complex tables keep their own scroll area. The full desktop week grid stays available on larger screens.
- **Weather** — Open the alert for the affected booking. Only an admin or the assigned instructor can confirm local conditions and allow a class. See [weather holds](operations.md#weather-holds).

For a mobile smoke test, check 320, 390 and 430 CSS pixels, then rotate to landscape. Open the menu, toggle the theme, type a note, expand vehicle reporting and check that the last action scrolls above the tabs. Verify learner booking controls and the office timetable filters separately. Browser emulation checks layout and touch interactions. Physical devices are still needed to verify the native keyboard, install prompts and safe-area insets.
