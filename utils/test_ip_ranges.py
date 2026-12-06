"""Task 0013: an activity's allowed IP ranges accept CIDR, first-last (and the short last-octet form) and one IP."""
import ipaddress
from unittest import TestCase

from utils.ip_ranges import ip_in_ranges, parse_ip_range


def ip(text):
    return ipaddress.ip_address(text)


class ParseIPRange(TestCase):
    def test_cidr_network(self):
        self.assertEqual(parse_ip_range("10.20.0.0/16"), (ip("10.20.0.0"), ip("10.20.255.255")))

    def test_one_address(self):
        self.assertEqual(parse_ip_range("190.25.10.42"), (ip("190.25.10.42"), ip("190.25.10.42")))

    def test_first_to_last(self):
        self.assertEqual(parse_ip_range("10.20.0.125-10.20.0.145"), (ip("10.20.0.125"), ip("10.20.0.145")))

    def test_short_last_octet(self):
        self.assertEqual(parse_ip_range("10.20.0.200-230"), (ip("10.20.0.200"), ip("10.20.0.230")))

    def test_spaces_are_ignored(self):
        self.assertEqual(parse_ip_range(" 10.20.0.200 - 230 "), (ip("10.20.0.200"), ip("10.20.0.230")))

    def test_invalid_rows_are_refused(self):
        for bad in ["10.20.0.145-10.20.0.125",  # last before first
                    "10.20.0.1-300",  # octet out of range
                    "10.20.0.1-::1",  # IPv4 to IPv6
                    "10.20.0.300", "not an ip", "10.20.0.0/33", "10.20.0.1-"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_ip_range(bad)


class IPInRanges(TestCase):
    def test_lab_range_inclusive_at_both_ends(self):
        rows = ["10.20.0.125-10.20.0.145"]
        self.assertTrue(ip_in_ranges(ip("10.20.0.125"), rows))
        self.assertTrue(ip_in_ranges(ip("10.20.0.145"), rows))
        self.assertFalse(ip_in_ranges(ip("10.20.0.124"), rows))
        self.assertFalse(ip_in_ranges(ip("10.20.0.146"), rows))

    def test_mixed_rows(self):
        rows = ["10.20.0.0/16", "190.25.10.42", "10.30.0.200-230"]
        self.assertTrue(ip_in_ranges(ip("10.20.99.1"), rows))
        self.assertTrue(ip_in_ranges(ip("190.25.10.42"), rows))
        self.assertTrue(ip_in_ranges(ip("10.30.0.210"), rows))
        self.assertFalse(ip_in_ranges(ip("10.30.0.231"), rows))
        self.assertFalse(ip_in_ranges(ip("8.8.8.8"), rows))

    def test_ipv6_never_matches_ipv4_rows(self):
        self.assertFalse(ip_in_ranges(ip("::1"), ["10.0.0.0/8"]))

    def test_invalid_rows_never_match(self):
        self.assertFalse(ip_in_ranges(ip("10.20.0.1"), ["garbage", "10.20.0.9-1"]))
