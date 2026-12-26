# Connect a YouTube channel (about 15 minutes, once)

You do this yourself, signed in to the Google account that owns the channel. Never paste the client secret into a chat.
Screen names marked (*) were not checked on a live Google screen, so the wording may differ slightly.

## A. Make the Google app
1. Open https://console.developers.google.com/apis/library and sign in.
2. Create a project. Any name works, for example "Autopilot".
3. Search for **YouTube Data API v3**, open it and click **Enable**.
4. Do the same for **YouTube Analytics API**.
5. Open https://console.cloud.google.com/auth/overview/personal and set the app up as **Personal** (*).
   Personal means only you use it. The sign-in then doesn't run out every 7 days, and Google shows no "unverified app" warning.
   This choice can't be changed later for that project. When clients arrive, we make a second project for them.
6. Open https://console.developers.google.com/auth/clients and click **Create client**.
7. Choose **Desktop app**, give it a name and click **Create**.
8. Keep the window open. Google shows the client secret only this once.

## B. Put the two values on the PC
1. Open `C:\Claude\Projects\youtube-autopilot\.env` in Notepad.
2. Add these two lines, with your own values after the equals signs:
   ```
   YOUTUBE_CLIENT_ID=
   YOUTUBE_CLIENT_SECRET=
   ```
3. Save and close.

## C. Connect the channel
1. In a terminal in the project folder, run:
   ```powershell
   .venv\Scripts\python.exe -m autopilot.youtube connect --project bangla-comedy
   ```
2. Google's page opens. Pick the account, then the channel, tick every box and allow access. If a box is missed, the terminal says so: run the command again.
3. The terminal says `Connected: <your channel>`, and the project page on the dashboard shows the channel with a tick.

From then on, approved videos upload by themselves. The app can upload videos and read figures. It can't delete or edit anything.

## Good to know
- Videos are marked "not made for kids".
- The AI label is left unset. YouTube asks for it on realistic content, and says non-realistic animation doesn't need it.
- YouTube allows 100 uploads a day through this route, far more than we make.
- To disconnect: delete `.youtube\bangla-comedy.json`, and remove the app at https://myaccount.google.com/permissions.

Sources, checked 23 December 2026:
[upload quota](https://developers.google.com/youtube/v3/determine_quota_cost),
[public uploads without an audit](https://developers.google.com/youtube/v3/revision_history),
[Personal apps](https://support.google.com/cloud/answer/15549945),
[client secrets](https://support.google.com/cloud/answer/15549257),
[AI label](https://support.google.com/youtube/answer/14328491).
