"""Policy tests require only the standard library."""

import unittest

from security_scan import EXPECTED, evaluate


def check(scope="demo", kind="jar", severity="CRITICAL", fixed="", baseline=(), **changes):
    finding = {
        "PkgName": "sample",
        "InstalledVersion": "1.0",
        "VulnerabilityID": "CVE-test",
        "Severity": severity,
        "FixedVersion": fixed,
        **changes,
    }
    results = [
        {
            "Type": name,
            "Packages": [{"Name": "sample", "Version": "1.0"}],
            "Vulnerabilities": [finding] if name == kind else [],
        }
        for name in EXPECTED[scope]
    ]
    return evaluate(scope, {"Results": results}, baseline, {"sample==1.0"})


class SecurityPolicyTests(unittest.TestCase):
    def test_block_critical_even_without_fix(self):
        self.assertTrue(check()[1])

    def test_image_high_requires_fix(self):
        self.assertFalse(check(severity="HIGH")[1])
        self.assertTrue(check(severity="HIGH", fixed="2")[1])

    def test_medium_is_reported_only(self):
        found, blocked, _ = check(severity="MEDIUM", fixed="2")
        self.assertTrue(found)
        self.assertFalse(blocked)

    def test_known_finding_remains_visible(self):
        baseline = check()[1]
        found, blocked, known = check(baseline=baseline)
        self.assertEqual(known, found)
        self.assertFalse(blocked)

    def test_same_count_does_not_hide_new_findings(self):
        baseline = check()[1]
        for change in (
            {"VulnerabilityID": "CVE-other"},
            {"scope": "tests"},
            {"kind": "debian"},
            {"PkgName": "other"},
            {"InstalledVersion": "1.1"},
            {"fixed": "2"},
        ):
            with self.subTest(change=change):
                self.assertTrue(check(baseline=baseline, **change)[1])

    def test_high_escalation_is_blocked(self):
        baseline = check(severity="HIGH", fixed="2")[1]
        self.assertTrue(check(severity="CRITICAL", fixed="2", baseline=baseline)[1])

    def test_no_python_exceptions(self):
        for scope, kind in (("pins", "pip"), ("tests", "python-pkg")):
            baseline = check(scope, kind, "HIGH")[1]
            self.assertTrue(check(scope, kind, "HIGH", baseline=baseline)[1])

    def test_incomplete_scan_is_an_error(self):
        with self.assertRaises(ValueError):
            evaluate("demo", {"Results": []}, set())

    def test_unscanned_pin_is_an_error(self):
        result = {"Type": "pip", "Packages": [{"Name": "sample", "Version": "1.0"}]}
        with self.assertRaises(ValueError):
            evaluate("pins", {"Results": [result]}, set(), {"sample==1.0", "other==2"})
