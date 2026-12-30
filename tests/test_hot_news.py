"""hot_news: loc tin cu, bo trung, mot nguon hong khong lam mat cac nguon khac."""
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hot_news as hn  # noqa: E402

NOW = datetime(2026, 12, 30, 2, tzinfo=timezone.utc).timestamp()


def rss(*rows):
    item = lambda h, t: f'<item><title><![CDATA[{t}]]></title><pubDate>{format_datetime(datetime.fromtimestamp(NOW - h * 3600, timezone.utc))}</pubDate></item>'
    return ('<rss><channel>' + ''.join(item(*r) for r in rows) + '<item><title>khong gio</title></item></channel></rss>').encode()


class Reply:
    def __init__(self, content=b''):
        self.content = content

    def json(self):
        return {'finance': {'result': [{'quotes': [{'symbol': 'GLD'}]}]}}


class HotNews(unittest.TestCase):
    def test_sorted_deduped_fresh_and_survives_dead_feed(self):
        def fetch(url):
            if 'bbci' in url:
                raise OSError('mang')
            if 'aljazeera' in url:
                return Reply(b'<html>hong')
            return Reply(rss((5, 'US strikes A'), (40, 'tin cu'), (1, 'Gold  falls')) if 'cnbc' in url else rss((2, 'US Strikes A!')))
        d = hn.collect(NOW, fetch)
        self.assertEqual([r[2] for r in d['tin']], ['Gold falls', 'US Strikes A!'])
        self.assertEqual(d['tin'][0][:2], ['08:00 30/12', 'CNBC'])
        self.assertEqual((d['trending_yahoo'], len(d['loi'])), (['GLD'], 2))


if __name__ == '__main__':
    unittest.main()
