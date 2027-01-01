# accessible-ha user guide

accessible-ha is a keyboard and screen-reader friendly desktop client for Home Assistant. It connects to your existing Home Assistant installation; it is not a Home Assistant server.

## Contents

- [Installation](#installation)
- [Getting started](#getting-started)
- [Connection settings](#connection-settings)
- [Main window](#main-window)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Finding and controlling entities](#finding-and-controlling-entities)
- [Favourites and views](#favourites-and-views)
- [History and calendars](#history-and-calendars)
- [Ask Assist](#ask-assist)
- [Startup summary](#startup-summary)
- [Administration centre](#administration-centre)
- [Developer tools](#developer-tools)
- [Settings](#settings)
- [Live updates](#live-updates)
- [macOS notes](#macos-notes)
- [Linux notes](#linux-notes)
- [Application updates](#application-updates)
- [Troubleshooting and reporting problems](#troubleshooting-and-reporting-problems)

## Installation

Download the package for your computer from the [latest release](https://github.com/kieranlittle667/accessible-ha/releases/latest).

### Windows

64-bit Windows 10 or later is required. Extract the entire ZIP to a folder you can write to, and run `accessible-ha.exe` from that folder. Keep the executable with the other files. Windows may display a warning because the package doesn't have an Authenticode signature.

### macOS

1. Download `accessible-ha-macOS-arm64.zip` for Apple silicon or `accessible-ha-macOS-x86_64.zip` for Intel.
2. Quit any running copy of accessible-ha. Open the ZIP in Finder and move `accessible-ha.app` to Applications, or to your own Applications folder if you can't write to the system folder.
3. Open the app from there. macOS may ask for Local Network or Keychain access again when the signing identity changes.

From 0.4.7, the Intel download also runs natively on Apple silicon. If you're using an older Intel copy on an Apple silicon Mac, you can update as usual without switching downloads.

### Linux

Download `accessible-ha-Linux-x86_64.tar.gz` and unpack it anywhere you can write to. Run `accessible-ha` from the unpacked `accessible-ha` folder. To add it to your application menu, copy `accessible-ha.desktop` to `~/.local/share/applications` and set its `Exec` line to the full path of the `accessible-ha` program.

You need a 64-bit distribution with glibc 2.34 or later, such as Ubuntu 22.04, Debian 12 or Fedora 36, or newer, and a GTK 3 desktop. Credentials are stored in your desktop keyring, so GNOME Keyring or KWallet (the Secret Service) must be running and unlocked. See [Linux notes](#linux-notes).

## Getting started

1. Open accessible-ha.
2. Press Ctrl+Shift+C on Windows or Command+Shift+C on Mac, or choose Application > Connect to Home Assistant.
3. Enter the base address of your Home Assistant server, such as `https://ha.example.com`.
4. Choose **Sign in with browser**, sign in on Home Assistant's login page and return to the app.
5. In the Views list, select Areas, All entities, or a device type such as Lights. Press Enter to open the view.
6. Use the arrow keys to select an entity in Items.
7. Press Enter or Space to perform its main action. To see the available actions first, use Shift+F10 on Windows or Option+M on Mac.

For example, select a light and press Enter to toggle it. Press Shift+Enter to adjust its first available control, such as brightness. Use the actions menu to see other controls.

## Connection settings

The connection dialog contains:

- **Home Assistant address:** the base URL of your server, not a dashboard or API endpoint.
- **Home Assistant API token:** alternatively, create a long-lived access token in your Home Assistant user profile and paste it here.
- **Private certificate file:** optional PEM or CRT certificate for a server using a private certificate authority. It's used only for this connection.
- **Sign in with browser:** opens Home Assistant's login page. The app receives the authorisation result through a short-lived local loopback address.

Browser sign-in stores a refresh token, not your Home Assistant password. Tokens are stored in Windows Credential Manager, macOS Keychain or your Linux desktop keyring, not in ordinary preferences.

HTTPS is recommended. Local HTTP is available after a warning, but exposes tokens and commands on the network. A normal account is sufficient for ordinary controls; administration requires the appropriate Home Assistant permissions.

## Main window

The window has two main lists:

- **Views:** Logbook, Favourites, Areas, All entities and available entity-type views.
- **Items:** the contents of the selected view.

Tab and Shift+Tab move between controls. Use the arrow keys to navigate. In both lists, type part of a name to jump to it, or press the same letter again for the next match. A pause starts a new name: about a third of a second in Views, or a second in Items. You can type names in the Administration centre, Developer tools and Settings lists too. Press Enter in Views to move into the selected view.

The Actions menu changes according to the selected item. The status bar shows the selected entity, its state and the available primary and secondary actions.

## Keyboard shortcuts

### Navigation and application commands

| Action | Windows | Mac |
|---|---|---|
| Move between controls | Tab / Shift+Tab | Tab / Shift+Tab |
| Move in a list | Up / Down | Up / Down |
| First / last item | Home / End | Option+Up / Down |
| Jump to a name | Type letters | Type letters |
| Open a view | Enter | Return |
| Go to view 1–9 | Ctrl+1–9 | Command+1–9 |
| Move selected view up / down | Alt+Up / Down | Navigation menu |
| Find entities | Ctrl+F | Command+F |
| Connect | Ctrl+Shift+C | Command+Shift+C |
| Refresh | F5 | Command+R |
| Settings | Ctrl+, | Command+, |
| Check for updates | Shift+F1 | Shift+F1 |
| Exit | Alt+X | Quit in the accessible-ha menu |

### Entity and administration commands

| Action | Windows | Mac |
|---|---|---|
| Main action | Enter / Space | Return / Space |
| First adjustable control | Shift+Enter | Shift+Return |
| More actions | Shift+F10 / Applications key | Option+M / VO+Shift+M |
| Ask Assist | Ctrl+Shift+S | Command+Shift+S |
| Administration centre | Ctrl+Shift+A | Command+Shift+A |
| Developer tools | Ctrl+Shift+D | Command+Shift+D |

VO means your VoiceOver modifier. The Actions menu also provides access to the selected entity's commands.

## Finding and controlling entities

Press Ctrl+F (Command+F on Mac), enter a name, area, entity type or state, and confirm. The matching entities appear in All entities. Clear the search to show everything again.

Enter or Space performs the main action. Shift+Enter opens the first adjustable control, if available. More actions opens a menu of additional commands for that entity.

Examples of available controls:

- **Lights:** toggle, brightness and supported colour controls.
- **Climate:** target temperature, HVAC mode and supported presets.
- **Media players:** playback, volume, mute, tracks, shuffle, repeat and supported sound modes.
- **Fans:** speed, oscillation and supported presets.
- **Covers:** open, close, stop and supported position controls.
- **Locks and alarm panels:** lock, unlock and supported arming or latch controls; enter a code where required.
- **Scenes, scripts, buttons and automations:** activate, run, press or enable and disable as applicable.

If Home Assistant has no current value for a control, such as a fan's speed while a preset is on, you can still set it. The dialog says "current value not reported", and the number it starts at isn't the device's current setting.

The actions depend on what the entity advertises. Some custom entities expose only their state. Use **View details** in the actions menu for entity information.

Unlocking, opening a lock latch and opening a garage, gate or door cover require confirmation.

## Favourites and views

Select an entity, open More actions and choose **Add to favourites**. To remove it, choose **Remove from favourites**. Open the Favourites view to find saved entities.

To reorder views, select a view and use Alt+Up or Alt+Down on Windows, or choose **Move selected view up** or **Move selected view down** in Navigation on Mac.

Open Navigation > Settings to choose which entity-type views are shown. To include entities marked hidden, diagnostic or configuration by Home Assistant, use Navigation > Show hidden and diagnostic entities. The Updates view always lists update entities, apart from ones you've hidden yourself.

## History and calendars

Select an entity and choose **View history** in its actions menu. History shows the last 24 hours, newest first.

Use Logbook to browse recent activity; up to 2,000 entries are retained in the app's list. Press Enter on an entry to review its details.

For a calendar, choose **View upcoming events** to list events for the next 14 days.

## Ask Assist

Press Ctrl+Shift+S (Command+Shift+S on Mac), or choose Actions > Ask Assist. Enter a request for your configured Home Assistant conversation agent and read its response. Assist capabilities depend on the server and agent configuration.

## Startup summary

When accessible-ha first connects, it lists any repairs and Home Assistant updates that need attention. It doesn't appear if there's nothing to show, and it waits until you're in the main window with no other dialog open.

Select an item to read its details, or press Enter to go to it. Repairs open in the Administration centre and updates open in the Updates view. Press Escape to close the summary.

You can deal with a repair without leaving the summary:

- **Fix** starts Home Assistant's own fix, if it has one. See [Repairs](#repairs).
- **Ignore** hides the repair in Home Assistant too, and takes it off the list.
- **More information** opens the repair's guide in your web browser, if it has one.

Ignored repairs aren't included. Choose what is in Settings.

## Administration centre

Open Administration > Administration centre. Choose a category from Manage, select an item and review its details. Use Tab to reach available commands.

The connected administration centre provides:

- **Dashboards:** view and edit supported JSON configuration. YAML dashboards are read-only.
- **Automations and scripts:** create, edit, run, enable or disable and delete where supported; view automation traces.
- **Notifications:** review and dismiss persistent notifications.
- **Repairs:** read each repair's description, severity and integration, and fix or ignore it. See [Repairs](#repairs).
- **Integrations with problems:** see which integrations aren't working and the reason, if Home Assistant gives one. Choose **Reload** to try one again. If it can't be reloaded, restart Home Assistant. Integrations you've disabled aren't listed.
- **Low batteries:** see which batteries are at or below the level chosen in Settings, lowest first. Batteries that only report being low come last. Entities hidden in Home Assistant aren't listed.
- **Maintenance:** see which entities are unavailable, grouped by integration. Entities the integration hasn't supplied since Home Assistant started are listed separately, as it may have failed to load or they may no longer exist.
- **System information:** inspect server information.
- **Logs:** review warnings and the Home Assistant log. Select **Warnings and errors** and choose **Clear warnings** to empty the list in Home Assistant. It can't remove them one at a time. The full log isn't changed.

Configuration editing uses JSON rather than a visual editor. You can't add, remove or configure integrations or add-ons here. Administrative changes affect the real server; check the selected item before confirming.

### Repairs

Select a repair and read its details, which say whether Home Assistant has a fix for it.

To fix one:

1. Choose **Fix**. Some fixes finish straight away.
2. Read what the fix does in **Details**. If there's more than one, pick it in **Choose a fix**.
3. Fill in any fields, then press the button after them, usually **Submit**. Some fixes have several steps.

You'll hear whether it worked. Press Escape to cancel a fix before submitting it. A few can only be finished on Home Assistant's own Repairs page, and the app says so.

If there's no automatic fix, follow the description, or choose **More information** to open its guide in your web browser. Not every repair has a guide.

Choose **Ignore** to move a repair to the end of the list and leave it out of the startup summary. It's also ignored in Home Assistant. Choose **Stop ignoring** to bring it back.

Fixing and ignoring repairs need a Home Assistant administrator account.

## Developer tools

Open Administration > Developer tools. Select a tool and choose **Open selected tool**.

- **States:** filter entities and inspect their state and attributes. Setting a represented state does not necessarily operate the physical device.
- **Actions:** choose an action and its target, or enter it as YAML. See [Running an action](#running-an-action).
- **Events:** choose an event from the list, or type your own in **Event type**, add any data as YAML or JSON and press OK to fire it. The list shows the events something is listening for and how many listeners each has.
- **Templates:** enter a Home Assistant template, choose Render and read the result.

Use a test instance for unfamiliar or potentially disruptive actions.

### Running an action

1. Open **Actions** and choose an action. **About this action** describes it and its fields.
2. Choose a target entity, area or device if the action needs one.
3. Fill in the fields you want. Anything left empty, or at **Not set**, isn't sent.
4. Add anything else in **Additional data**, as YAML or JSON.
5. Choose **Run**.

The window stays open and says whether the action ran. If Home Assistant rejects it, you'll hear the reason. If the action returns a response, it opens as YAML.

For example, to play something on a Chromecast, choose `media_player.play_media` and select the Chromecast as the target. Enter the web address in **Media content ID** and its type in **Media content type**, such as `music` or `video/mp4`.

### Entering an action as YAML

Check **Edit as YAML** (Alt+Y on Windows) and type or paste the action into **Action YAML**. This is the same YAML that Home Assistant's own Developer tools use:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.living_room
data:
  media:
    media_content_id: https://example.com/song.mp3
    media_content_type: music
```

If there's a mistake in the YAML, the app says which line it's on and moves the cursor there. Enter one action at a time. An action copied from an automation works too.

Anything you've already filled in is carried over when you check or clear **Edit as YAML**. Settings without a field of their own appear in **Additional data**.

You can use templates in the data. They need a Home Assistant administrator account.

## Settings

Open Navigation > Settings (Ctrl+, on Windows or Command+, on Mac).

- **Entity type views:** select which views are shown using Toggle shown or hidden.
- **Global shortcut:** choose or configure a shortcut to bring accessible-ha to the foreground. Registration depends on the platform and whether another app already uses the shortcut.
- **Automatically check GitHub for app updates:** choose Startup, Hourly, Every 6 hours, Every 12 hours, Daily, Weekly or Never.
- **After connecting:** choose whether the startup summary shows repairs, available Home Assistant updates and unavailable entities. Clear all three check boxes to turn it off.
- **List batteries at or below:** choose the level for Low batteries in the Administration centre, from 5% to 50%. It's 20% unless you change it.

Confirm the dialog to save changes.

## Live updates

Entity state changes arrive over a WebSocket while connected. A background refresh every 60 seconds acts as a fallback. If the live connection drops, the app switches to 10-second polling and reports this in the status bar. Logbook is always refreshed every 10 seconds while it's open. Polling pauses when minimised. Use Application > Refresh for a manual refresh.

## macOS notes

accessible-ha has been tested with VoiceOver on macOS.

Use Option+M or the VoiceOver context menu command for entity actions. Command+R refreshes; R by itself jumps to matching names.

Allow Local Network access in System Settings > Privacy & Security > Local Network when connecting to a LAN server. Keychain prompts concern access to the stored token. Gatekeeper concerns the app's signing identity. See [Mac permissions](MACOS_PERMISSIONS.md) if prompts keep appearing.

## Linux notes

accessible-ha speaks through Orca when it is running, and through Speech Dispatcher otherwise. Orca 49 or later is needed for the Orca route. I haven't tested it with Orca yet, so please report anything that isn't announced properly.

The keyboard shortcuts are the Windows ones. Use Shift+F10 or the Menu key for entity actions.

Settings are in `~/.config/accessible-ha/accessible-ha.conf`, or under `$XDG_CONFIG_HOME` if you set it. The global show shortcut isn't available on Linux.

If saving a connection fails with a message about the desktop keyring, install and start GNOME Keyring or KWallet, unlock it, and try again.

## Application updates

Open Help > Check for updates, or press Shift+F1. Help > Version history opens the release history. Automatic check frequency is configurable in Settings.

On Linux, updates are manual. Help > Check for updates tells you when a new version is out and opens the release page. Download the new tarball and unpack it over your current copy.

On Windows, the previous version is deleted once the new one has started. Only the `Backups`, `Config`, `Logs` and `Settings` folders inside the app folder are carried over, so keep your own files elsewhere.

Packaged versions from 0.2.3 require signed update metadata and matching package hashes. If using an older version, manually install a current trusted release rather than relying on its old updater.

On Windows you can leave a File Explorer window open on the app folder while updating. Close any other copy of accessible-ha running from that folder first. If an update can't be installed, your current version opens again.

Keep the Mac app in Applications or your own Applications folder so it can update itself. Mac releases from 0.4.7 use Developer ID. If an older copy can't update or asks for Apple developer tools, quit it and [install the latest Mac package](#macos).

On Mac, accessible-ha checks the download before it quits. From 0.4.7, if macOS refuses to open an update, the updater tries to restore and reopen your previous version. See [Mac recovery instructions](MACOS_UPDATER.md#troubleshooting) if neither version opens.

## Troubleshooting and reporting problems

- **Cannot connect:** check the server address and whether Home Assistant is reachable. For a private CA, supply the appropriate certificate file.
- **Missing entity:** check the search filter, hidden entity-type views and Navigation > Show hidden and diagnostic entities.
- **Unavailable action:** check the entity's supported features and account permissions.
- **Mac network or Keychain prompt:** review the permissions described above.
- **Update fails:** use the latest release for a manual download or consult the updater logs and recovery notes.

Report problems on [GitHub](https://github.com/kieranlittle667/accessible-ha/issues). Include your app, Home Assistant, operating system and screen reader versions, what you did and what happened. For entity problems, include the entity type or integration and whether the action works in Home Assistant's web interface.

Update logs are in `Logs/Update.log` in the app folder on Windows or `~/Library/Logs/accessible-ha/Update.log` on Mac. Remove tokens, private addresses, household details and other personal information before sharing logs.

For security issues, use the [private reporting process](../SECURITY.md). See the [privacy policy](../PRIVACY.md) for information about stored data and network connections.
