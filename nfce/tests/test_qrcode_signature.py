from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import SignatureConfiguration, XMLVerifier
from signxml.algorithms import DigestAlgorithm, SignatureMethod

from nfce.services import NFCeService


class AuthorizationBoundary(Exception):
    """Stop at the mocked boundary; no fiscal request is sent."""


class QRCodeSignatureTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.directory = TemporaryDirectory(prefix="galley-test-cert-")
        cls.addClassCleanup(cls.directory.cleanup)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Isolated test")])
        now = datetime.now(timezone.utc)
        cls.certificate = (
            x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        cls.path = Path(cls.directory.name) / "test.p12"
        cls.path.write_bytes(pkcs12.serialize_key_and_certificates(
            b"test", key, cls.certificate, None,
            serialization.BestAvailableEncryption(b"test-only"),
        ))

    @patch("nfce.services.SerializacaoXML")
    def test_signed_xml_has_digest_and_valid_signature_after_qrcode(self, serializer):
        serializer.return_value.exportar.return_value = etree.fromstring(
            b'<NFe xmlns="http://www.portalfiscal.inf.br/nfe">'
            b'<infNFe Id="NFe42261200000000000000650010000000011000000010" '
            b'versao="4.00"><ide><cUF>42</cUF>'
            b'<dhEmi>2026-12-13T12:00:00-03:00</dhEmi><tpAmb>2</tpAmb></ide>'
            b'<total><ICMSTot><vNF>1.00</vNF></ICMSTot></total></infNFe></NFe>'
        )
        service = object.__new__(NFCeService)
        service.certificado = str(self.path)
        service.senha = "test-only"
        service.homologacao = True
        service.token = "000001"
        service.csc = "fake-test-csc"
        service.comunicacao_sefaz = Mock()
        service.comunicacao_sefaz.autorizacao.side_effect = AuthorizationBoundary

        with self.assertRaises(AuthorizationBoundary):
            service.send_nfce(Mock(), SimpleNamespace(id=1))

        service.comunicacao_sefaz.autorizacao.assert_called_once()
        xml = service.comunicacao_sefaz.autorizacao.call_args.kwargs["nota_fiscal"]
        namespaces = {"ds": "http://www.w3.org/2000/09/xmldsig#"}
        self.assertEqual(len(xml.xpath(
            "ds:Signature/ds:SignedInfo/ds:Reference/ds:DigestValue",
            namespaces=namespaces,
        )), 1)
        self.assertEqual(len(xml.xpath(".//*[local-name()='qrCode']")), 1)
        verified = XMLVerifier().verify(
            xml,
            x509_cert=self.certificate.public_bytes(serialization.Encoding.PEM),
            expect_config=SignatureConfiguration(
                signature_methods=frozenset({SignatureMethod.RSA_SHA1}),
                digest_algorithms=frozenset({DigestAlgorithm.SHA1}),
            ),
        )
        self.assertEqual(etree.QName(verified.signed_xml).localname, "infNFe")
