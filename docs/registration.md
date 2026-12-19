# Registration and phone verification

[Back to FirstGear](../README.md)

## Student registration and sign-in

1. Open [Register](http://127.0.0.1:8000/register/) while signed out. Choose a state and indicate whether you have a learner’s licence. The same Form 2 is available for all listed locations.
2. If you choose **No**, download the blank Form 2 PDF to fill by hand before submitting. Keep the downloaded document private. Registration does not submit a government application.
3. Enter a fictional name, a unique 10-digit phone starting with `000` such as `0000000817`, course, **Gender** (`Female`, `Male`, or `Prefer not to say`), **Preferred lesson time** (`Morning`, `Afternoon`, or `Evening` dropdown), and optional pickup area. An optional **Prefer woman instructor** checkbox appears only when **Female** or **Prefer not to say** is selected (and is cleared server-side for other choices). Choose a **passport-size photo** and check the preview. Select **Continue to verification**, then **Show demo code**. Enter the six digits shown and choose **Verify and continue**. Only then does the school receive a pending registration (reusing this browser's unconverted web or chatbox enquiry for the same phone). No charge or booking is created. A callback enquiry alone does not create a login.
4. Set and confirm your password in the same browser within 30 minutes. If you close the tab, use **Finish password setup** on the sign-in page in that session. Passwords must satisfy Django’s configured validators. Never reuse a real password.
5. [Sign in](http://127.0.0.1:8000/login/) with the registered phone and password. The phone accepts spaces, parentheses, hyphens and an optional Indian country code. The normalized ten digits, including leading zeros, are the account username. Existing staff and seeded accounts keep their original usernames.

### Passport photos

School registration requires one front-facing JPEG or PNG, up to 2 MB and 20 megapixels. Use a fictional sample from [the demo portraits](../core/demo_portraits/) when testing. Choose an image at least 140 × 180 pixels and centre the face. The preview uses a 7:9 crop. The server corrects orientation, removes camera metadata and saves a 280 × 360 JPEG after verification. It does not verify identity or check whether the image meets government passport rules.

Before verification, the processed image is held temporarily in the local cache for up to 30 minutes. If the session expires or the server restarts, select the file again. A callback request does not require a photo.

- Open **My record → Add or replace photo** or **Learning centre → Documents** to update it. Office staff can use the same controls on a learner’s record. Replacing an ID proof, address proof, or photo resets the corresponding office verification checkbox (`id_seen`, `address_proof_seen`, `photo_seen`) so staff re-verify it. Signed enrolment `signature` records cannot be deleted.
- Instructors see photos alongside assigned bookings and lesson tasks. A missing photo shows a neutral placeholder. Family links do not show photos.
- The application deletes the photo when the final training credit is consumed, including a charged late cancellation. For **Car + Licence**, the photo remains through the test and retests. Recording a pass deletes it. Staff can also [close a course manually](operations.md#course-completion-and-withdrawal).

#### If a photo is rejected

- If the file picker shows no suitable photo, export a still JPEG or PNG. HEIC, animated images and PDF files are unsupported.
- If the preview cuts off the face, choose a portrait with more space around the head. If a form error clears the file selection, choose the photo again before continuing.
- If verification reports that the photo expired, restart registration and select it again. Password recovery does not require a new photo.

### Tracking a registration

Open [Home](http://127.0.0.1:8000/home/) and refresh after the office updates the record. Use **View my record** to see your own details. For a walkthrough, sign into a second browser profile as `office_demo`, open **Learners**, search for the student and use the stage actions on their record.

| Student dashboard | Office action |
| --- | --- |
| Awaiting office review | Registration received |
| Trial requested | Staff recorded an optional trial request |
| Enrolled | Staff confirmed enrolment. The dashboard shows credits, balance and the next confirmed lesson when booked. |

Staff can enrol directly without a trial. After the course ends, the dashboard displays **Course completed** or **Withdrawn**. The office retains the original intake stage for reporting. See [course completion and withdrawal](operations.md#course-completion-and-withdrawal) for the deletion rules.

### Account limits and recovery

Select [Forgot password?](http://127.0.0.1:8000/forgot-password/) from sign-in, enter your registered number, request a code and verify it in the same browser. Set a new password within 30 minutes and sign in again. This also works if the initial password setup expired. Only active, non-withdrawn student accounts linked to a school registration with a matching phone and username are eligible. Staff, seeded username accounts, withdrawn learners, and unlinked records need operator assistance.

### Phone verification modes

Run `.\.venv\Scripts\python.exe manage.py migrate` before starting the updated server. The default `FIRSTGEAR_OTP_MODE=offline` works on loopback with fictional `000` numbers only. It displays the code to anyone using that flow, so it provides no proof of ownership. Keep demo data separate and never expose the offline server through a proxy or tunnel.

Codes allow five attempts within five minutes. Wait 60 seconds between requests, including when testing recovery just after registration. Each number allows five requests per hour and each client IP allows twenty. Failed deliveries count toward these limits. Registration and recovery expire after 30 minutes. Django database sessions contain the pending form details, provider handles and a temporary photo reference. The image bytes stay in the local memory cache until verification or expiry. Run `manage.py clearsessions` regularly to remove expired sessions. The next send prunes challenge rows older than one hour.

#### Enable Firebase SMS for an HTTPS environment

1. Register a Firebase web app. Enable Phone authentication, allow India in the SMS region policy and authorize your HTTPS domain. Follow [Firebase web phone authentication](https://firebase.google.com/docs/auth/web/phone-auth). Use standard reCAPTCHA. Review [SMS pricing](https://cloud.google.com/identity-platform/pricing), billing and quotas before sending. Start with Firebase fictional test numbers and configured codes in an isolated test project.
2. Set these environment variables in the server process and restart Django. Replace all example values with your own settings. Django does not read a .env file automatically.

```powershell
$env:FIRSTGEAR_OTP_MODE = "firebase"
$env:FIRSTGEAR_HOST = "school.example.com"
$env:FIREBASE_API_KEY = "web-api-key"
$env:FIREBASE_AUTH_DOMAIN = "project-id.firebaseapp.com"
$env:FIREBASE_PROJECT_ID = "project-id"
$env:FIREBASE_APP_ID = "web-app-id"
$env:FIREBASE_SERVER_KEY = "same-project-server-api-key"
```

3. Serve Django over HTTPS with secure cookies and ensure Django detects HTTPS. Configure trusted proxy handling and client IP forwarding at the deployment boundary if needed. Keep the demo development server private. Restrict the browser key to your site and the server key to Identity Toolkit and your server IP. If the separate server key is omitted, Django uses the web key, which can fail with browser-only restrictions. Never supply service account credentials as web config.
4. Test registration and recovery on the authorized domain. The browser loads Firebase for reCAPTCHA. Django [requests an SMS](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/sendVerificationCode) and [checks the code](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/signInWithPhoneNumber) directly with Google. This can create a Firebase phone account. Django keeps managing passwords and dashboard access. Firebase errors never enable on-screen codes. To return to a local demo, restart the isolated local checkout with `FIRSTGEAR_OTP_MODE=offline`.

Before public deployment, review phone consent, data retention, login throttling, SMS abuse controls and production hosting. The rest of this checkout is still a local demo.

Run the registration, photo access and deletion checks with `.\.venv\Scripts\python.exe manage.py test office.tests.PublicAndIntakeTests academy.test_portraits`.
