"""
Allowed IP ranges of an activity (task 0013). Each row of the activity form is one of:

  10.20.0.0/16              a CIDR network (the whole network)
  10.20.0.125-10.20.0.145   first to last address, both included (a lab of 21 PCs)
  10.20.0.200-230           the same, short form: the last number replaces the last octet
  10.20.0.42                one address

An address is allowed when it is inside one of the rows. Empty list = any address.
"""
import ipaddress


def parse_ip_range(text):
    """Return (first, last) as ip_address objects; raise ValueError when the text is not a valid row."""
    value = str(text).strip()
    if "-" not in value:
        network = ipaddress.ip_network(value, strict=False)
        return network.network_address, network.broadcast_address
    first_text, last_text = (part.strip() for part in value.split("-", 1))
    first = ipaddress.ip_address(first_text)
    if last_text.isdigit():
        if first.version != 4 or not 0 <= int(last_text) <= 255:
            raise ValueError(f"{text} is not a valid IP range")
        last = ipaddress.ip_address(".".join(first_text.split(".")[:3] + [last_text]))
    else:
        last = ipaddress.ip_address(last_text)
    if first.version != last.version or last < first:
        raise ValueError(f"{text} is not a valid IP range")
    return first, last


def ip_in_ranges(user_ip, ranges):
    """True when ``user_ip`` (ip_address) is inside one of the rows. Invalid rows never match."""
    for text in ranges:
        try:
            first, last = parse_ip_range(text)
        except ValueError:
            continue
        if first.version == user_ip.version and first <= user_ip <= last:
            return True
    return False
