# Publishing `orca-layerling` to Orca Cloud

This guide walks the repository owner through publishing the first public release (`v1.0.0`) of `orca-layerling` on [Orca Cloud](https://cloud.orcaslicer.com/) and connecting GitHub OIDC trusted publishing so every later `vX.Y.Z` tag publishes itself automatically.

All Orca Cloud UI steps below are verified against the official [Orca Cloud Help Guide — Plugins](https://cloud.orcaslicer.com/wiki/#plugins). Anything that requires a live logged-in Orca Cloud account or an actual release run to verify is explicitly marked **`[UNVERIFIED]`**.

---

## Owner Checklist

<!-- CHECKLIST_START -->
- [ ] **1. Wait for upstream protocol v1 to go live:** Confirm the automated issue **"Ready to publish on Orca Cloud"** has been opened by `.github/workflows/upstream-watch.yml` (meaning [`henmedia/layerling#2169`](https://github.com/henmedia/layerling/pull/2169) is merged and `https://layerling.com/?editor=1` serves `layerling:hello`).
- [ ] **2. Tag and push `v1.0.0`:**
  ```sh
  git checkout main
  git pull --ff-only
  git tag v1.0.0
  git push origin v1.0.0
  ```
- [ ] **3. Download `layerling_linux.py` from the GitHub Release:** Wait for `.github/workflows/release.yml` to finish creating the [`v1.0.0` GitHub Release](https://github.com/joaobordignon/orca-layerling/releases/tag/v1.0.0), then download the attached `layerling_linux.py` asset. (The `Publish to OrcaCloud` job is skipped with a notice on `v1.0.0` because `ORCA_PLUGIN_ID` is not set yet.)
- [ ] **4. Create the initial listing on Orca Cloud** ([wiki: Create a Plugin](https://cloud.orcaslicer.com/wiki/#plugins-create-a-plugin)):
  - Sign in to [Orca Cloud](https://cloud.orcaslicer.com/) and open **Plugins** (puzzle-piece icon in the left navigation) → **Shared** tab → click **+** in the bottom-right corner ([wiki: Plugins Overview](https://cloud.orcaslicer.com/wiki/#plugins-overview)).
  - **Type:** Select the appropriate plugin type if prompted *(exact dropdown option names in the live dialog are `[UNVERIFIED]`)*.
  - **Plugin files:** Upload `layerling_linux.py` (the `_linux` suffix marks it as a Linux plugin; [wiki: Before You Begin](https://cloud.orcaslicer.com/wiki/#plugins-before-you-begin)).
  - **Upload icon:** Upload `assets/icon.png` (512×512 PNG, ≤ 2 MB).
  - **Name:** `layerling` (parsed from the plugin metadata block or editable before publishing).
  - **Plugin Description:** Paste the Markdown contents of `docs/orca-cloud-description.md` (must be 100–10,000 characters for a public plugin).
  - **Version:** `1.0.0`
  - **Min. OrcaSlicer version:** `2.5.0`
  - **Tags:** e.g. `cad, modeling, layerling, utility` (comma-separated).
  - **Changelog:** Copy the `1.0.0` section from `CHANGELOG.md`.
  - **Public plugin:** Toggle **on** so the plugin is discoverable in Plugin Hub.
  - Click **Create plugin** and review the automated security/audit check results before confirming publication *(exact post-review confirmation button label is `[UNVERIFIED]`)*.
    > **Note on automated review:** The automated review may flag that the plugin runs `/bin/sh` with a helper script it writes (needed for the D-Bus hand-off to the running OrcaSlicer instance). If flagged, report the exact review text in a GitHub issue on `joaobordignon/orca-layerling`.
- [ ] **5. Connect GitHub OIDC publishing** ([wiki: Publish from GitHub](https://cloud.orcaslicer.com/wiki/#publish-from-github)):
  - In **Plugins** → **Shared**, open the newly created `layerling` plugin and click **Edit plugin** ([wiki: Edit a Plugin](https://cloud.orcaslicer.com/wiki/#plugins-edit-a-plugin)).
  - Scroll to **GitHub publishing**, enter `joaobordignon/orca-layerling` in the `owner/repository` field, and click **Connect**.
  - Copy the **Release workflow URL for this plugin**:
    ```text
    https://api.orcaslicer.com/api/v1/plugin-publish/plugins/<PLUGIN-ID>/releases
    ```
- [ ] **6. Set the `ORCA_PLUGIN_ID` repository variable on GitHub:**
  - Extract `<PLUGIN-ID>` from the Release workflow URL *(exact `<PLUGIN-ID>` format, e.g. UUID vs. slug, is `[UNVERIFIED]` until a listing is created)*.
  - In `joaobordignon/orca-layerling` on GitHub, go to **Settings → Secrets and variables → Actions → Variables** tab → **New repository variable**.
  - Set Name to `ORCA_PLUGIN_ID` and Value to `<PLUGIN-ID>` (only the ID segment, not the full URL).
- [ ] **7. Remove any hand-installed copy before subscribing on Orca Cloud:**
  - Remove a hand-installed copy (`~/.config/OrcaSlicer/orca_plugins/layerling-tab`) before subscribing on Orca Cloud, or two `layerling` tabs will load at the same time (one from `orca_plugins/layerling-tab` and one from `orca_plugins/_subscribed/<user>/<key>/`).
- [ ] **8. Later releases (`v1.0.1`, `v1.1.0`, …) publish themselves:**
  - Update the plugin version, add a matching `## X.Y.Z` section in `CHANGELOG.md`, merge to `main`, and push tag `vX.Y.Z`.
  - `.github/workflows/release.yml` runs tests, builds `dist/layerling_linux.py`, verifies the tag matches the plugin version, creates the GitHub Release, and publishes the release to Orca Cloud via OIDC (`audience=orcacloud`, `id-token: write`, no secrets).
<!-- CHECKLIST_END -->

---

## Step-by-Step Reference & Wiki Citations

### 1. Upstream Protocol Watch (`.github/workflows/upstream-watch.yml`)

Until [`henmedia/layerling#2169`](https://github.com/henmedia/layerling/pull/2169) is merged and live, `v1.0.0` stays **untagged**.

- `.github/workflows/upstream-watch.yml` runs once daily (at `08:17 UTC`) and can also be triggered manually via **Actions → Watch Upstream Layerling Protocol → Run workflow**.
- It checks:
  1. `GET https://api.github.com/repos/henmedia/layerling/pulls/2169` → `merged == true` (and records `merge_commit_sha`).
  2. Whether the protocol is live via **either** of two signals:
     - **Chunk scan:** `https://layerling.com/?editor=1` or any of its Next.js static + dynamic webpack JS chunks contains `layerling:hello`.
     - **Upstream release tag:** The latest `henmedia/layerling` release (`GET /repos/henmedia/layerling/releases/latest`, its `tag_name`) contains the PR `#2169` merge commit (`GET /repos/henmedia/layerling/compare/{merge_commit_sha}...{tag}` returns `status` of `ahead` or `identical`).
- When the PR is merged **and** either signal fires, it opens the issue **"Ready to publish on Orca Cloud"** once (reporting in the issue body which signal(s) fired, and checking existing open and closed issues first so it never duplicates).

### 2. First Release (`v1.0.0`) and Manual Orca Cloud Listing

Orca Cloud requires the initial plugin listing to be created through the web dialog before connecting a GitHub repository ([wiki: Create a Plugin](https://cloud.orcaslicer.com/wiki/#plugins-create-a-plugin), [wiki: Publish from GitHub](https://cloud.orcaslicer.com/wiki/#publish-from-github)).

1. **Tag `v1.0.0`:**
   When you push `v1.0.0`, `.github/workflows/release.yml` runs:
   - Python (`python3 -m unittest discover -s tests`) and Node (`node --test tests/host.test.js`) tests plus `python3 tools/build.py`.
   - Version check ensuring tag `v1.0.0` matches `version = "1.0.0"` in the plugin and extracting the `1.0.0` section from `CHANGELOG.md`.
   - GitHub Release creation attaching `dist/layerling_linux.py`.
   - Because `vars.ORCA_PLUGIN_ID` is not set yet, the `skip-orcacloud` job emits a notice and `publish` is skipped.
2. **Create the Plugin on Orca Cloud:**
   Follow the fields in Checklist item 4 above. Key constraints documented in the wiki:
   - **Target OS suffix** ([wiki: Before You Begin](https://cloud.orcaslicer.com/wiki/#plugins-before-you-begin)): Every uploaded `.py` or `.whl` filename must carry a valid target OS suffix (`linux`, `linux_x86_64`, `linux_arm64`, `win`, `macosx`, `any`, etc.). Our build outputs `layerling_linux.py`.
   - **Icon** ([wiki: Create a Plugin](https://cloud.orcaslicer.com/wiki/#plugins-create-a-plugin)): PNG, JPG, WEBP, or GIF up to 2 MB (`assets/icon.png`).
   - **Description** ([wiki: Publish from GitHub — Keep the description in the repository](https://cloud.orcaslicer.com/wiki/#publish-from-github)): 100 to 10,000 characters for a public plugin (`docs/orca-cloud-description.md`).
   - **Automated Review** ([wiki: Create a Plugin](https://cloud.orcaslicer.com/wiki/#plugins-create-a-plugin)): Clicking **Create plugin** runs an automated check and displays the result before publishing.

### 3. Connecting GitHub Publishing (OIDC)

Per [wiki: Publish from GitHub](https://cloud.orcaslicer.com/wiki/#publish-from-github):

1. Open **Plugins → Shared → layerling → Edit plugin**.
2. Under **GitHub publishing**, enter `joaobordignon/orca-layerling` and click **Connect**.
   - Connecting a repository does not grant Orca Cloud access to your GitHub account; it records that GitHub Actions OIDC tokens from `joaobordignon/orca-layerling` (with `audience=orcacloud`) are authorized to publish releases for this plugin.
3. Copy the **Release workflow URL for this plugin**:
   ```text
   https://api.orcaslicer.com/api/v1/plugin-publish/plugins/YOUR-PLUGIN-ID/releases
   ```
4. Save `YOUR-PLUGIN-ID` as the repository variable `ORCA_PLUGIN_ID` in GitHub (**Settings → Secrets and variables → Actions → Variables**). No secrets or tokens are needed ([wiki: Plugins FAQ — Do I need a token or secret to publish from GitHub?](https://cloud.orcaslicer.com/wiki/#plugins-faq-do-i-need-a-token-or-secret-to-publish-from-github)).

### 4. Subsequent Releases (`v1.0.1+`)

Once `ORCA_PLUGIN_ID` is set:

1. Bump the plugin version (`1.0.1`), add a `## 1.0.1` section to `CHANGELOG.md`, and merge to `main`.
2. Tag and push `v1.0.1`:
   ```sh
   git tag v1.0.1
   git push origin v1.0.1
   ```
3. `.github/workflows/release.yml` builds and tests `dist/layerling_linux.py`, creates the GitHub Release, and runs the `publish` job (copied from [wiki: Publish from GitHub](https://cloud.orcaslicer.com/wiki/#publish-from-github)):
   - Requests a short-lived OIDC token from GitHub Actions (`$ACTIONS_ID_TOKEN_REQUEST_URL&audience=orcacloud`).
   - Sends a `multipart/form-data` `POST` with `metadata` (`{"version": "...", "changelog": "..."}`) and `files=@dist/layerling_linux.py` to `https://api.orcaslicer.com/api/v1/plugin-publish/plugins/${{ vars.ORCA_PLUGIN_ID }}/releases`.
   - Expects HTTP `201` and prints only `{status, version, level: .security.level}` so detailed security check results are not leaked in public logs.
   - **Troubleshooting status codes** ([wiki: Publish from GitHub](https://cloud.orcaslicer.com/wiki/#publish-from-github)):
     - `401`: The repository running the workflow does not match the repository connected in **Edit plugin → GitHub publishing**, or `ORCA_PLUGIN_ID` is wrong.
     - Version error: The tag version is not strictly higher than the current published version on Orca Cloud.
     - `503`: An automated check did not finish in time; re-run the failed job in GitHub Actions.

---

## Items Marked `[UNVERIFIED]`

The following details could not be verified without an authenticated Orca Cloud creator session or before PR `#2169` is deployed:

1. **`[UNVERIFIED]` Exact "Type" dropdown options in Create Plugin dialog:** The wiki states *"In the Create plugin dialog, select a Type if you want to specify the plugin type"*, and mentions **Resource textures** for texture packs, but does not enumerate all dropdown labels for Python tab plugins.
2. **`[UNVERIFIED]` Post-review confirmation button in Create Plugin dialog:** The wiki notes *"Click Create plugin to start the automated review. You will see the result before anything is published"*, without showing the final confirmation screen after the automated check completes.
3. **`[UNVERIFIED]` Exact format of `<PLUGIN-ID>`:** Shown as `YOUR-PLUGIN-ID` in the wiki's template URL (`https://api.orcaslicer.com/api/v1/plugin-publish/plugins/YOUR-PLUGIN-ID/releases`).
4. **`[UNVERIFIED]` Live OIDC publish round-trip against `api.orcaslicer.com`:** Cannot be executed until the initial listing is created on Orca Cloud and `ORCA_PLUGIN_ID` is configured.
5. **`[UNVERIFIED]` Chunk layout of `layerling.com` after PR `#2169` merges:** `.github/workflows/upstream-watch.yml` scans the editor HTML, all `<script src="/_next/static/...">` tags, and all dynamic chunk paths parsed from the Next.js `webpack-*.js` runtime (verified against live `layerling.com`, discovering 88 chunks today).
