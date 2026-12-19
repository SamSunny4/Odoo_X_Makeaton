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

### Mobile UI & Dark Mode
- **Dark / Light toggle:** Top-right **Dark / Light** button on every page ([static/core/theme.js](../static/core/theme.js)), persisted in `localStorage` (`fg-theme`) with a pre-paint initializer in [templates/base.html](../templates/base.html) to avoid flash on reload. Also syncs `<meta name="theme-color">`.
- **Two coordinated themes:**
  - **Public landing & registration (`body.landing`):** `#DDDCDB` stone, `#FD7B41` orange, `#EDBF9B` peach, and `#3C4044` charcoal (with dark-mode variants in [office/static/office/landing.css](../office/static/office/landing.css)).
  - **Internal dashboards:** Royal Cobalt / Midnight Navy / Sky Blue tokens in [static/core/base.css](../static/core/base.css) shared by `revenue.css`, `office.css`, `timetable.css`, `fleet.css`, and `week.css`.
- **Mobile layout (`≤ 48rem`):** Fixed bottom tab bar for signed-in roles (Admin: Home, Timetable, Learners, Fleet, Revenue; Instructor: Home, Schedule; Learner: Home, Schedule, Progress, Record), `viewport-fit=cover` safe-area insets, `16px` inputs (prevents iOS Safari auto-zoom), and `44px` minimum tap targets.
- **Landing page sections & photography:** Photorealistic hero (`office/static/office/firstgear-pune-real.jpg`), **Real roads, calm training** 2-card showcase (`firstgear-fleet-banner.jpg`, `firstgear-lesson-scene.jpg`), followed by redesigned **Choose your course** cards with tier badges, metadata chips, and checkmark inclusions. Preview all brand assets at **`http://127.0.0.1:8000/static/brand/preview.html`**.
