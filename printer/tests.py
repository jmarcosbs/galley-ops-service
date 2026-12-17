import os
from unittest import TestCase
from unittest.mock import patch

from printer.client import PrinterClient


class PrinterClientProxyTests(TestCase):
    @patch.dict(os.environ, {
        "PRINTER_SERVER_URL": "http://printer.example:8000",
        "PRINTER_HTTP_PROXY": "http://tailscale:1055",
    })
    @patch("printer.client.requests.post")
    def test_print_uses_printer_proxy(self, post):
        post.return_value.status_code = 200
        PrinterClient().print_dashboard_summary({})
        self.assertEqual(post.call_args.kwargs["proxies"], {
            "http": "http://tailscale:1055", "https": "http://tailscale:1055",
        })

    @patch.dict(os.environ, {"PRINTER_HTTP_PROXY": ""})
    @patch("printer.client.requests.get")
    def test_health_without_configured_proxy(self, get):
        PrinterClient().health()
        self.assertIsNone(get.call_args.kwargs["proxies"])
