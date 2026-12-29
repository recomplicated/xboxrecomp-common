#!/usr/bin/env python3
"""Pack a game's library into an Android app (no Gradle): a NativeActivity around one .so.

    android-app.py --lib build/libbo4_app.so --package org.xboxrecomp.bo4 --label "Burnout Revenge"
                   --out bin/bo4.apk

Needs the Android SDK (ANDROID_HOME, or %LOCALAPPDATA%/Android/Sdk) and a JDK (JAVA_HOME, or
Android Studio's). Signed with the SDK's usual debug key (~/.android/debug.keystore): for the
user's own tablet, never to be handed out, as the library holds code made from the game.
The app's folders and env.txt: the toolkit's src/video/fb_present_android.c.
"""
import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from xml.sax.saxutils import quoteattr

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package={package}
    android:versionCode="1" android:versionName="0">
    <uses-sdk android:minSdkVersion="33" android:targetSdkVersion="36" />
    <uses-feature android:name="android.hardware.touchscreen" android:required="false" />
    <uses-feature android:name="android.hardware.gamepad" android:required="false" />
    <!-- Back is a key, for the renderer's settings menu (Android 16 stops sending it otherwise). -->
    <!-- No tagged heap pointers: the runtime makes guest addresses by subtracting them. -->
    <application android:label={label} android:hasCode="false" android:allowBackup="false"
        android:extractNativeLibs="false" android:allowNativeHeapPointerTagging="false"
        android:enableOnBackInvokedCallback="false"
        android:debuggable="true" android:appCategory="game"
        android:theme="@android:style/Theme.NoTitleBar.Fullscreen">
        <activity android:name="android.app.NativeActivity" android:exported="true"
            android:launchMode="singleTask" android:screenOrientation="sensorLandscape"
            android:configChanges="layoutDirection|locale|fontScale|orientation|uiMode|density|screenLayout|screenSize|smallestScreenSize|keyboard|keyboardHidden|navigation"
            android:preferMinimalPostProcessing="true">
            <meta-data android:name="android.app.lib_name" android:value={lib} />
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""


def newest(folder):
    found = sorted((p for p in folder.iterdir() if p.is_dir()),
                   key=lambda p: [int(n) if n.isdigit() else 0
                                  for n in p.name.replace("-", ".").split(".")])
    if not found:
        sys.exit(f"nothing in {folder}")
    return found[-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lib", required=True, type=pathlib.Path)
    ap.add_argument("--package", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    a = ap.parse_args()

    sdk = pathlib.Path(os.environ.get("ANDROID_HOME") or
                       pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk")
    java = pathlib.Path(os.environ.get("JAVA_HOME") or "C:/Program Files/Android/Android Studio/jbr")
    tools = newest(sdk / "build-tools")
    platform = newest(sdk / "platforms") / "android.jar"
    exe = ".exe" if os.name == "nt" else ""
    key = pathlib.Path.home() / ".android/debug.keystore"
    if not key.is_file():
        sys.exit(f"no {key}: build any app in Android Studio once, or make it with keytool")

    def run(*cmd):
        subprocess.run([str(c) for c in cmd], check=True)

    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        lib = a.lib.name[3:-3]          # libNAME.so
        (t / "AndroidManifest.xml").write_text(
            MANIFEST.format(package=quoteattr(a.package), label=quoteattr(a.label), lib=quoteattr(lib)),
            encoding="utf-8")
        run(tools / f"aapt2{exe}", "link", "-o", t / "base.apk", "-I", platform,
            "--manifest", t / "AndroidManifest.xml")
        # Stored, so the loader maps it straight from the package.
        with zipfile.ZipFile(t / "base.apk", "a") as z:
            z.write(a.lib, f"lib/arm64-v8a/{a.lib.name}", zipfile.ZIP_STORED)
        run(tools / f"zipalign{exe}", "-f", "-P", "16", "4", t / "base.apk", t / "aligned.apk")
        run(java / f"bin/java{exe}", "-jar", tools / "lib/apksigner.jar", "sign", "--ks", key,
            "--ks-pass", "pass:android", "--v4-signing-enabled", "false",
            "--out", t / "signed.apk", t / "aligned.apk")
        a.out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(t / "signed.apk", a.out)
    print(f"{a.out} ({a.out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
