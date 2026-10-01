# credentials/

Place your Google Service Account JSON key file here:

    credentials/service-account-key.json

**This folder is git-ignored. Never commit the key file.**

## How to get the key
1. Google Cloud Console → IAM & Admin → Service Accounts
2. Select (or create) your service account
3. Keys tab → Add Key → Create new key → JSON → Download
4. Rename the downloaded file to `service-account-key.json` and place it here

## Required API access
Enable these two APIs in your Google Cloud project:
- Google Sheets API
- Google Drive API (needed to resolve hyperlinks in cells)

Then share the Master Sheet with the service account's email address
(it ends in `@...iam.gserviceaccount.com`) with **Viewer** permission.
