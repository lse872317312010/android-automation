"""Validate native framework JUnit evidence; never attest physical devices."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

CLASS = "dev.androidautomation.harness.FrameworkContractTest"
EXPECTED = {
    "ocrLoopRejectsDelayedFrame",
    "ocrLoopVerifiesRealScreenshots",
    "ocrLoopRejectsDuplicateTargets",
    "ocrLoopRejectsIgnoredInput",
    "ocrLoopRejectsAlreadyCompleted",
    "ocrLoopReadOnlyNeverRequestsInput",
    "fixtureScreenshotAndSingleInjectedTap",
    "closedFixtureRejectsInput",
    "shippedBundleWithAndroidValues",
    "ownedBitmapCopyCanBeRecycledWithoutInvalidatingSource",
    "privateDirectoryRenameRetainsBaselineOnFailure",
}


def validate(results):
    files = sorted(Path(results).rglob("*.xml"))
    if not files:
        raise ValueError("Native JUnit reports missing")
    seen = set()
    for file in files:
        root = ET.parse(file).getroot()
        if root.tag not in ("testsuite", "testsuites"):
            raise ValueError("Unexpected JUnit root")
        parents = {child: parent.tag for parent in root.iter() for child in parent}
        for node in root.iter():
            if node.tag in ("failure", "error", "skipped", "disabled", "ignored"):
                raise ValueError("Native tests failed or skipped")
            if node.tag in ("testsuite", "testsuites"):
                if node is not root and (
                    node.tag != "testsuite" or parents[node] not in ("testsuite", "testsuites")
                ):
                    raise ValueError("Unexpected native suite placement")
                for field in ("failures", "errors", "skipped", "disabled", "ignored"):
                    if not re.fullmatch(r"0+", node.get(field, "0")):
                        raise ValueError("Invalid native failure/skip count")
                # Check each summary independently, including aggregate wrappers.
                total = node.get("tests")
                if total is not None and (
                    not re.fullmatch(r"[0-9]+", total)
                    or int(total) != sum(1 for _ in node.iter("testcase"))
                ):
                    raise ValueError("Native suite testcase count mismatch")
        for case in root.iter("testcase"):
            if parents[case] != "testsuite":
                raise ValueError("Native testcase outside a suite")
            # Gradle normally omits these optional markers. If supplied, they
            # must be compatible with a completed, passing run.
            for field in ("status", "result"):
                marker = case.get(field)
                if marker is not None and marker.strip().lower() not in (
                    "run", "passed", "success", "completed", "ok",
                ):
                    raise ValueError("Native testcase did not report a passing run")
            for field in ("skipped", "disabled", "ignored"):
                if case.get(field, "false").strip().lower() not in ("false", "0"):
                    raise ValueError("Native testcase was not executed")
            identity = (case.get("classname"), case.get("name"))
            if identity in seen:
                raise ValueError("Duplicate native testcase")
            seen.add(identity)
    expected = {(CLASS, name) for name in EXPECTED}
    if seen != expected:
        raise ValueError("Native testcase inventory mismatch")
    return len(seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--api", required=True, type=int)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    # Never leave an earlier successful receipt behind after a rejected rerun.
    output.unlink(missing_ok=True)
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit) or args.api < 26:
        raise ValueError("Invalid evidence identity")
    count = validate(args.results)
    report = {
        "schema": "android-framework-contract.v1",
        "tier": "partial_T3_framework",
        "visualLoop": "emulator_pixels_mlkit_portable_policy",
        "productionAdapterValidated": False,
        "deviceValidation": "not_established",
        "commit": args.commit,
        "scriptSha256": hashlib.sha256(Path(args.bundle).read_bytes()).hexdigest(),
        "emulatorApi": args.api,
        "testCount": count,
        "status": "passed",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
