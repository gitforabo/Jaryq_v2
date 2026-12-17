import asyncio
import xml.etree.ElementTree as ET
from typing import Optional, List, Dict, Tuple
from xml.sax.saxutils import escape
import httpx
from app.config import settings


class RemoteEnergySoapClient:
    """Асинхронный клиент SOAP 1.1 RPC/Encoded для службы WAService (IRemoteEnergy)."""

    def __init__(self):
        self.endpoint = settings.SOAP_ENDPOINT
        self.login_user = settings.SOAP_LOGIN
        self.login_pass = settings.SOAP_PASSWORD
        self.srv_login = settings.SOAP_SRV_LOGIN
        self.srv_pass = settings.SOAP_SRV_PASSWORD
        self._session_key: Optional[str] = None
        self._lock = asyncio.Lock()
        self._client: Optional[httpx.AsyncClient] = None

    def invalidate_session(self) -> None:
        """Безопасный сброс кешированного ключа SOAP-сессии (например, после рестарта WAService)."""
        self._session_key = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=20.0)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    def _envelope(self, body_xml: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:urn="urn:RemoteEnergyIntf-IRemoteEnergy">'
            f"<soapenv:Body>{body_xml}</soapenv:Body>"
            "</soapenv:Envelope>"
        )

    async def _post_soap(self, operation: str, body_xml: str, timeout: float = 15.0) -> ET.Element:
        headers = {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f'"urn:RemoteEnergyIntf-IRemoteEnergy#{operation}"',
        }
        client = self._get_client()
        resp = await client.post(
            self.endpoint,
            content=self._envelope(body_xml).encode("utf-8"),
            headers=headers,
            timeout=timeout,
        )
        resp.raise_for_status()
        return ET.fromstring(resp.text)

    @staticmethod
    def _find_tag_text(root: ET.Element, local_name: str) -> str:
        for el in root.iter():
            tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
            if tag == local_name:
                return el.text or ""
        return ""

    async def login(self, force: bool = False) -> str:
        async with self._lock:
            if self._session_key and not force:
                return self._session_key
            body = (
                '<urn:Login soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                f'<UserLogin xsi:type="xsd:string">{escape(self.login_user)}</UserLogin>'
                f'<Password xsi:type="xsd:string">{escape(self.login_pass)}</Password>'
                '<SessionKey xsi:type="xsd:string"></SessionKey>'
                "</urn:Login>"
            )
            root = await self._post_soap("Login", body)
            ret = self._find_tag_text(root, "return").strip().lower()
            sk = self._find_tag_text(root, "SessionKey").strip()
            if ret != "true" or not sk:
                raise RuntimeError(f"SOAP Login не удался (return={ret})")
            self._session_key = sk
            return sk

    async def logout(self) -> None:
        async with self._lock:
            if self._session_key:
                sk = self._session_key
                self._session_key = None
                try:
                    body = (
                        '<urn:Logout soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                        f'<SessionKey xsi:type="xsd:string">{escape(sk)}</SessionKey>'
                        "</urn:Logout>"
                    )
                    await self._post_soap("Logout", body, timeout=5.0)
                except Exception:
                    pass
            await self.aclose()

    async def _call_with_relogin(self, operation: str, build_body, timeout: float = 15.0) -> Tuple[int, str]:
        for attempt in range(2):
            sk = await self.login(force=(attempt > 0))
            root = await self._post_soap(operation, build_body(sk), timeout=timeout)
            ret_str = self._find_tag_text(root, "return").strip()
            ret_code = int(ret_str) if ret_str.lstrip("-").isdigit() else -1
            xml_res = self._find_tag_text(root, "XMLResult")
            if ret_code == 0 or attempt == 1:
                return ret_code, xml_res
        return -1, ""

    async def list_params(self, device_id: int) -> List[Dict[str, str]]:
        def _body(sk: str) -> str:
            return (
                '<urn:ListParams soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                f'<SessionKey xsi:type="xsd:string">{escape(sk)}</SessionKey>'
                f'<DeviceID xsi:type="xsd:int">{int(device_id)}</DeviceID>'
                '<XMLResult xsi:type="xsd:string"></XMLResult>'
                "</urn:ListParams>"
            )

        ret_code, xml_res = await self._call_with_relogin("ListParams", _body)
        if ret_code != 0 or not xml_res.strip():
            return []
        params = []
        root = ET.fromstring(xml_res)
        for p in root.findall(".//Param"):
            params.append(
                {
                    "id": p.attrib.get("ID", ""),
                    "device_id": p.attrib.get("DeviceID", ""),
                    "name": p.attrib.get("Name", ""),
                    "caption": (p.text or "").strip(),
                }
            )
        return params

    async def set_value(self, param_id: int, val_out: float) -> Tuple[bool, int, str]:
        def _body(sk: str) -> str:
            return (
                '<urn:SetValue soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                f'<SessionKey xsi:type="xsd:string">{escape(sk)}</SessionKey>'
                f'<SrvLogin xsi:type="xsd:string">{escape(self.srv_login)}</SrvLogin>'
                f'<srvPwd xsi:type="xsd:string">{escape(self.srv_pass)}</srvPwd>'
                f'<ParamID xsi:type="xsd:int">{int(param_id)}</ParamID>'
                f'<ValOut xsi:type="xsd:double">{float(val_out)}</ValOut>'
                '<XMLResult xsi:type="xsd:string"></XMLResult>'
                "</urn:SetValue>"
            )

        ret_code, xml_res = await self._call_with_relogin("SetValue", _body, timeout=20.0)
        ok = ret_code == 0
        if xml_res:
            try:
                el = ET.fromstring(xml_res)
                ws = el.attrib.get("WorkStatus", "0")
                if ws not in ("0", ""):
                    ok = False
            except Exception:
                pass
        return ok, ret_code, xml_res


soap_client = RemoteEnergySoapClient()
