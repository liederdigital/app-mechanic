from setuptools import setup

APP = ['app_mechanic.py']
DATA_FILES = []
OPTIONS = {
    'argv_emulation': False,
    'iconfile': 'AppMechanic.icns',
    'includes': ['objc', 'Foundation', 'AppKit', 'PyObjCTools.AppHelper'],
    'plist': {
        'CFBundleName': 'App Mechanic',
        'CFBundleDisplayName': 'App Mechanic',
        "CFBundleIdentifier": "com.liederdigital.appmechanic",
        "CFBundleVersion": "0.6.11",
        "CFBundleShortVersionString": "0.6.11",
        "NSHumanReadableCopyright": "© 2026 Lieder Digital, LLC. All rights reserved.",
        'CFBundleGetInfoString': "App Mechanic 0.6.11 - macOS App Updater and Scanner",
        'LSUIElement': True, # Runs in the background (no Dock icon), relying on the web browser for UI
    }
}

setup(
    app=APP,
    name="App Mechanic",
    version=OPTIONS["plist"]["CFBundleShortVersionString"],
    data_files=DATA_FILES,
    options={'py2app': OPTIONS},
)
