from unittest import TestCase
from unittest.mock import patch

from nfce.services import NFCeService


class InitializationTests(TestCase):
    @patch("nfce.services.Emitente")
    @patch("nfce.services.ComunicacaoSefaz")
    @patch("nfce.services.certificate_for_pynfe", return_value=("test.p12", "test-only"))
    @patch.dict("os.environ", {"NFCE_ENVIRONMENT": "homologacao"}, clear=True)
    def test_initialization_uses_certificate_helper(self, certificate, sefaz, issuer):
        service = NFCeService()
        certificate.assert_called_once_with()
        self.assertEqual(service.certificado, "test.p12")
        self.assertEqual(service.senha, "test-only")
        self.assertTrue(service.homologacao)
        sefaz.assert_called_once_with("sc", "test.p12", "test-only", True)
        issuer.assert_called_once()
        self.assertEqual(sefaz.return_value.mock_calls, [])

    @patch("nfce.services.ComunicacaoSefaz")
    @patch("nfce.services.certificate_for_pynfe", side_effect=ValueError("invalid test PEM"))
    def test_invalid_certificate_does_not_initialize_sefaz(self, certificate, sefaz):
        with self.assertRaisesRegex(ValueError, "invalid test PEM"):
            NFCeService()
        sefaz.assert_not_called()
