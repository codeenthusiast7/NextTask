"""python-for-android hook: register NotesProvider in AndroidManifest.xml."""
from pathlib import Path

PROVIDER = """    <provider
        android:name="org.nexttask.nexttask.NotesProvider"
        android:authorities="${applicationId}.notes"
        android:exported="false"
        android:grantUriPermissions="true" />
"""


def before_apk_assemble(toolchain):
    # runs after the manifest is generated and before Gradle packages it
    manifest = Path(toolchain._dist.dist_dir) / "src" / "main" / "AndroidManifest.xml"
    text = manifest.read_text(encoding="utf-8")

    if "org.nexttask.nexttask.NotesProvider" in text:
        return

    if "</application>" not in text:
        raise RuntimeError(f"No </application> tag in {manifest}")

    manifest.write_text(text.replace("</application>", PROVIDER + "</application>", 1),
                        encoding="utf-8")
    print("manifest_hook: added NotesProvider")
