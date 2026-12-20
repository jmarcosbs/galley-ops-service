import os
import requests
from printer.types import (
    PrinterBillInputType,
    PrinterDashboardSummaryInputType,
    PrinterOrderInputType,
    PrinterSuccessResponseType,
    PrinterErrorResponseType,
    PrinterSuccessHealthResponseType,
    PrinterErrorResponseHealthType,
)


class PrinterClient:
    def __init__(self):
        self.base_url = (os.environ.get("PRINTER_SERVER_URL") or "").rstrip("/")
        proxy = (os.environ.get("PRINTER_HTTP_PROXY") or "").strip()
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        # token = os.environ.get("PRINTER_TOKEN")
        # envia o content type nos headers
        self.headers = {"Content-Type": "application/json"}

    def _post(self, path: str, payload: dict, job_key: str | None = None) -> requests.Response:
        url = f"{self.base_url}{path}"
        headers = dict(self.headers)
        if job_key:
            headers["Idempotency-Key"] = job_key
        response = requests.post(url, json=payload, timeout=10, proxies=self.proxies, headers=headers)
        if response.status_code >= 500:
            # Padroniza mensagem de erro do driver para não vazar detalhes internos
            message = "Erro no servidor da impressora"
            try:
                data = response.json()
                message = data.get("detail") or message
            except ValueError:
                if response.text:
                    message = response.text
            raise requests.HTTPError(message, response=response)
        return response

    def health(
        self,
    ) -> PrinterSuccessHealthResponseType | PrinterErrorResponseHealthType:
        url = f"{self.base_url}/health"
        return requests.get(url, timeout=10, proxies=self.proxies)

    def print_bar(
        self, order_payload: PrinterOrderInputType, *, job_key: str | None = None
    ) -> PrinterSuccessResponseType | PrinterErrorResponseType:
        return self._post("/print-bar", order_payload, job_key=job_key)

    def print_kitchen(
        self, order_payload: PrinterOrderInputType, *, job_key: str | None = None
    ) -> PrinterSuccessResponseType | PrinterErrorResponseType:
        return self._post("/print-kitchen", order_payload, job_key=job_key)

    def print_bill(
        self, bill_payload: PrinterBillInputType, *, job_key: str | None = None
    ) -> PrinterSuccessResponseType | PrinterErrorResponseType:
        return self._post("/print-bill", bill_payload, job_key=job_key)

    def print_dashboard_summary(
        self, summary_payload: PrinterDashboardSummaryInputType
    ) -> PrinterSuccessResponseType | PrinterErrorResponseType:
        return self._post("/print-dashboard-service-fee", summary_payload)
