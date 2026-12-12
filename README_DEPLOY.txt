ROADWISE — STREAMLIT COMMUNITY CLOUD DEPLOYMENT

FILES
- streamlit_app.py: browser interface for RoadWise.
- initial_data/roadwise.db: byte-for-byte copy of the supplied roadwise(2).db.
- reference_original/roadwise(2).py: untouched copy of the supplied Tkinter source, for reference only. The Streamlit app does not import or modify it.
- requirements.txt: Streamlit dependency.

IMPORTANT
Tkinter cannot run inside a browser. streamlit_app.py provides a browser interface using the supplied RoadWise database and copied business logic. The original Tkinter file is included unchanged; the desktop interface itself cannot be identical in a browser. No gateway key is included in this ZIP.

FREE DEPLOYMENT
1. Extract this ZIP.
2. Create a PRIVATE GitHub repository.
3. Upload the CONTENTS of this folder to the repository root. Do not put the whole folder inside another folder. Keep initial_data/roadwise.db.
4. Open https://share.streamlit.io/ and sign in with GitHub.
5. Choose Create app. Select your repository, branch, and streamlit_app.py as the main file.
6. In Advanced settings / Secrets, add this line, replacing the placeholder with the exact 64-character contents of your existing gateway(2).key file:

GATEWAY_KEY = "PASTE_EXISTING_KEY_CONTENTS_HERE"

7. Deploy.

DATABASE LIMITATION ON FREE HOSTING
The app copies initial_data/roadwise.db to its runtime data folder at startup. It does not edit the supplied database file in the repository. Streamlit Community Cloud does not provide durable local storage; records changed online may be lost after restarts or redeployments. This is suitable for a demonstration, not reliable permanent production records. Download backups from Reports & Backup regularly.

SECURITY
- Never upload gateway(2).key or put its contents in GitHub.
- Keep the repository private because the database contains existing records.
- Payments in the supplied system are simulated, not real transactions.
