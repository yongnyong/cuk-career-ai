"""Check robots before public crawler requests. Unverifiable rules stop collection."""
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests


class RobotsDenied(RuntimeError):
    pass


def assert_allowed(session, url):
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        raise RobotsDenied('Invalid public source URL')
    origin = f'{parts.scheme}://{parts.netloc}'
    policies = getattr(session, '_public_robots', None)
    if policies is None:
        session._public_robots = policies = {}
    if origin not in policies:
        try:
            response = session.get(origin + '/robots.txt', timeout=20, allow_redirects=False)
            parser = RobotFileParser()
            if response.status_code == 404:
                parser.parse([])
            elif response.status_code == 200 and 'html' not in response.headers.get('content-type', '').lower() and '<html' not in response.text.lower():
                parser.parse(response.text.lstrip('\ufeff').splitlines())
            else:
                raise RobotsDenied(f'Robots rules unverifiable: {origin} ({response.status_code})')
        except requests.RequestException as exc:
            raise RobotsDenied(f'Robots rules unavailable: {origin}') from exc
        policies[origin] = parser
    ua = session.headers.get('User-Agent', '*')
    policy = policies[origin]
    if not policy.can_fetch(ua, url):
        raise RobotsDenied(f'Robots policy disallows: {url}')
    if policy.crawl_delay(ua) or policy.request_rate(ua):
        # These collectors do not yet implement per-origin crawl-delay/request-rate.
        raise RobotsDenied(f'Robots timing rules require explicit support: {origin}')


def checked_get(session, url, **kwargs):
    assert_allowed(session, url)
    response = session.get(url, allow_redirects=False, **kwargs)
    if 300 <= response.status_code < 400:
        raise RobotsDenied(f'Redirect requires separate policy verification: {url}')
    return response
