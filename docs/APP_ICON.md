# CASTIEL app icon

The application icon is adapted from the existing Castiel sigil at
`assets/interface/symbols/castiel.png`. The white sigil and matte-black tile
fit the monochrome theme; small 16/24px sizes keep the central glyph and ring,
while larger sizes retain the surrounding markings. The ICO embeds 16, 24,
32, 48, 64, 128 and 256px RGBA PNG frames. A standalone PNG is also supplied.
No runtime image processing or new dependency is required.

The entry point sets a stable Windows AppUserModelID
(`CASTIEL.DesktopAssistant`) before constructing QApplication. Qt sets this
icon for the app, main chat window and tray; the title bar and animated
desktop character remain unchanged. Other platforms use the same Qt icon.
If assets are missing, the loader falls back to the existing sigil/avatar
and finally Qt's standard computer icon.

Windows may display a previously pinned shortcut's old icon until the user
re-pins it or updates that shortcut's IconLocation. If creating a standalone
CASTIEL shortcut, use the ICO file above as the shortcut's icon. No shortcut,
registry entry, Python executable, Windows icon cache or system icon is
modified by this update. Launch the usual app and inspect its running
taskbar button and notification area to verify the result.
