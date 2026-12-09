# SWAMN Control Center

Autonomous surface vehicle (USV) ground control station, ESP32/LoRa firmware, and Raspberry Pi companion stack.

---

## Quick Install for Windows (No Python or VS Code Needed)

1. Go to the **[Releases](../../releases)** page of this repository.
2. Download either:
   - **`SWAMN_Control_Center_Setup.exe`** *(recommended — single-file Windows installer)*, **or**
   - **`SWAMN_Control_Center_Windows.zip`** *(extract the zip and double-click `Install_SWAMN.bat`, or run `SWAMN_Control_Center.exe` directly)*.
3. **If Windows SmartScreen appears** (*"Windows protected your PC"*): click **More info** → **Run anyway**.

Both options install per-user to `%LOCALAPPDATA%\Programs\SWAMN Control Center` (no Admin prompt required), add **Desktop** and **Start Menu** shortcuts, and register an uninstaller in Windows **Apps & Features**.

User settings, saved paths, and captures are stored in `%LOCALAPPDATA%\SWAMN_Control_Center`.

---

## Running or Building from Source (Developers)

### Run from Python
```powershell
cd pc_controller
pip install -r requirements.txt
python swamn_control_center.py
```

### Build the Standalone Windows App & Release ZIP
```powershell
cd pc_controller
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File build_app.ps1 -PackageZip
```
This produces:
- `pc_controller/dist/SWAMN_Control_Center/SWAMN_Control_Center.exe`
- `pc_controller/SWAMN_Control_Center_Windows.zip`

### Automated GitHub Releases
Pushing a version tag (e.g., `v4.1.0`) or triggering **Actions → Build & Release SWAMN Control Center** automatically builds both `SWAMN_Control_Center_Setup.exe` and `SWAMN_Control_Center_Windows.zip` and attaches them to a GitHub Release.
