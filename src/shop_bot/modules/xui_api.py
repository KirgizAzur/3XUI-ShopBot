import uuid
from datetime import datetime, timedelta
import logging
from urllib.parse import urlparse
from typing import List, Dict

from py3xui import Api, Client, Inbound

from shop_bot.data_manager.database import get_host, get_key_by_email, get_setting
from shop_bot.modules.happ_encryption import encrypt_subscription_url_via_api_async, should_encrypt_for_happ

logger = logging.getLogger(__name__)

def login_to_host(host_url: str, api_token: str, inbound_id: int):
    import requests
    import json
    from types import SimpleNamespace
    
    try:
        base_url = host_url.rstrip('/')
        logger.info(f"Подключение к {base_url} с Bearer Token")
        
        headers = {
            "Authorization": f"Bearer {api_token}",
            "Accept": "application/json",
            "Content-Type": "application/json"
        }
        
        # Пробуем разные варианты API
        api_urls = [
            f"{base_url}/panel/api/inbounds/list",
            f"{base_url}/api/inbounds/list",
            f"{base_url}/inbounds/list",
        ]
        
        response_data = None
        for url in api_urls:
            try:
                resp = requests.get(url, headers=headers, verify=False, timeout=10)
                if resp.status_code == 200:
                    response_data = resp.json()
                    logger.info(f"API работает на {url}")
                    break
            except:
                continue
        
        if not response_data:
            logger.error("Не удалось подключиться к API ни по одному из адресов")
            return None, None
        
        inbounds_list = response_data.get('obj', [])
        target_inbound = None
        for inbound in inbounds_list:
            if inbound.get('id') == inbound_id:
                target_inbound = inbound
                break
        
        if not target_inbound:
            logger.error(f"Inbound с ID {inbound_id} не найден")
            return None, None
        
        # Создаём простой объект для совместимости
        class SimpleInbound:
            def __init__(self, data):
                self.id = data.get('id')
                self.port = data.get('port')
                self.settings = data.get('settings')
                self.stream_settings = data.get('streamSettings')
        
        class SimpleApi:
            def __init__(self, base_url, api_token):
                self.base_url = base_url
                self.api_token = api_token
                self.inbound = self.InboundHandler(self)
            
            class InboundHandler:
                def __init__(self, parent):
                    self.parent = parent
                
                def get_by_id(self, inbound_id):
                    headers = {"Authorization": f"Bearer {self.parent.api_token}"}
                    resp = requests.get(f"{self.parent.base_url}/panel/api/inbounds/list", headers=headers, verify=False)
                    if resp.status_code == 200:
                        data = resp.json()
                        for inbound in data.get('obj', []):
                            if inbound.get('id') == inbound_id:
                                return SimpleInbound(inbound)
                    return None
                
                def update(self, inbound_id, inbound_obj):
                    headers = {"Authorization": f"Bearer {self.parent.api_token}", "Content-Type": "application/json"}
                    data = {
                        "id": inbound_id,
                        "settings": inbound_obj.settings,
                        "streamSettings": inbound_obj.stream_settings
                    }
                    resp = requests.post(f"{self.parent.base_url}/panel/api/inbounds/update/{inbound_id}", 
                                        headers=headers, json=data, verify=False)
                    return resp.status_code == 200
        
        simple_api = SimpleApi(base_url, api_token)
        simple_inbound = SimpleInbound(target_inbound)
        
        return simple_api, simple_inbound
        
    except Exception as e:
        logger.error(f"Ошибка: {e}", exc_info=True)
        return None, None

def get_connection_string(inbound: Inbound, user_uuid: str, host_url: str, remark: str) -> str | None:
    if not inbound: return None
    settings = inbound.stream_settings.reality_settings.get("settings")
    if not settings: return None
    
    public_key = settings.get("publicKey")
    fp = settings.get("fingerprint")
    server_names = inbound.stream_settings.reality_settings.get("serverNames")
    short_ids = inbound.stream_settings.reality_settings.get("shortIds")
    port = inbound.port
    
    if not all([public_key, server_names, short_ids]): return None
    
    parsed_url = urlparse(host_url)
    short_id = short_ids[0]
    
    connection_string = (
        f"vless://{user_uuid}@{parsed_url.hostname}:{port}"
        f"?type=tcp&security=reality&pbk={public_key}&fp={fp}&sni={server_names[0]}"
        f"&sid={short_id}&spx=%2F&flow=xtls-rprx-vision#{remark}"
    )
    return connection_string

async def get_plain_subscription_link(user_uuid: str, host_url: str, host_name: str | None = None, sub_token: str | None = None) -> str:
    """Build plain subscription URL without encryption.
    Priority:
    1) Host-specific subscription_url (xui_hosts.subscription_url)
    2) Fallback: domain/host_url + default path
    Supports optional token replacement if base contains "{token}".

    Returns plain subscription link (never encrypted).
    """
    host_base = None
    try:
        if host_name:
            host = get_host(host_name)
            if host:
                host_base = (host.get("subscription_url") or "").strip()
    except Exception:
        host_base = None

    base = (host_base or "").strip()

    plain_url = None

    if sub_token:
        if base:
            plain_url = base.replace("{token}", sub_token) if "{token}" in base else f"{base.rstrip('/')}/{sub_token}"
        else:
            domain = (get_setting("domain") or "").strip()
            parsed = urlparse(host_url)
            hostname = domain if domain else (parsed.hostname or "")
            scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
            plain_url = f"{scheme}://{hostname}/sub/{sub_token}"
    elif base:
        plain_url = base
    else:
        domain = (get_setting("domain") or "").strip()
        parsed = urlparse(host_url)
        hostname = domain if domain else (parsed.hostname or "")
        scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
        plain_url = f"{scheme}://{hostname}/sub/{user_uuid}?format=v2ray"

    return plain_url


async def get_subscription_link(user_uuid: str, host_url: str, host_name: str | None = None, sub_token: str | None = None) -> str:
    """Build subscription URL with the following priority:
    1) Host-specific subscription_url (xui_hosts.subscription_url)
    2) Fallback: domain/host_url + default path
    Supports optional token replacement if base contains "{token}".

    If happ encryption is enabled, returns encrypted link in format happ://crypt3/...
    ВАЖНО: Шифрование применяется ТОЛЬКО для приложения Happ
    """
    # Получаем обычную ссылку
    plain_url = await get_plain_subscription_link(user_uuid, host_url, host_name, sub_token)

    # Проверяем, нужно ли шифровать ссылку для Happ
    if should_encrypt_for_happ(host_name):
        try:
            encrypted_url = await encrypt_subscription_url_via_api_async(plain_url)
            if encrypted_url:
                logger.info(f"Ссылка подписки зашифрована для Happ (хост: '{host_name or 'unknown'}')")
                return encrypted_url
            else:
                logger.warning(f"Не удалось зашифровать ссылку для Happ, возвращаем обычную (хост: '{host_name or 'unknown'}')")
        except Exception as e:
            logger.error(f"Ошибка при шифровании ссылки подписки для Happ: {e}", exc_info=True)

    # Возвращаем обычную ссылку если шифрование отключено или не удалось
    return plain_url


async def get_app_subscription_link(user_uuid: str, host_url: str, host_name: str | None = None, sub_token: str | None = None, app_type: str = "plain") -> str:
    """Get subscription link for specific app type.

    Args:
        user_uuid: User UUID
        host_url: Host URL
        host_name: Host name (optional)
        sub_token: Subscription token (optional)
        app_type: Type of app - "happ", "v2raytun", "streisand", or "plain"

    Returns:
        Subscription link formatted for the specified app:
        - "happ": Encrypted link (happ://crypt3/...) if encryption enabled, otherwise plain
        - "v2raytun": Always plain subscription link
        - "streisand": Always plain subscription link
        - "plain": Always plain subscription link
    """
    # Получаем обычную ссылку
    plain_url = await get_plain_subscription_link(user_uuid, host_url, host_name, sub_token)

    # Только для Happ применяем шифрование (если включено)
    if app_type == "happ" and should_encrypt_for_happ(host_name):
        try:
            encrypted_url = await encrypt_subscription_url_via_api_async(plain_url)
            if encrypted_url:
                logger.info(f"Ссылка подписки зашифрована для Happ (хост: '{host_name or 'unknown'}')")
                return encrypted_url
            else:
                logger.warning(f"Не удалось зашифровать ссылку для Happ, возвращаем обычную (хост: '{host_name or 'unknown'}')")
        except Exception as e:
            logger.error(f"Ошибка при шифровании ссылки подписки для Happ: {e}", exc_info=True)

    # Для всех остальных приложений (v2raytun, streisand) или если шифрование отключено/не удалось
    return plain_url


async def shorten_url_via_shortio(original_url: str) -> str | None:
    """Shorten URL using short.io API.

    Args:
        original_url: The URL to shorten (can be custom protocol like happ://)

    Returns:
        Shortened HTTPS URL or None if failed
    """
    import aiohttp

    api_key = get_setting("shortio_api_key")
    domain = get_setting("shortio_domain")

    if not api_key or not domain:
        logger.warning("short.io API key or domain not configured")
        return None

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.short.io/links",
                json={
                    "originalURL": original_url,
                    "domain": domain,
                    "allowDuplicates": False,
                    "skipQS": False,
                    "archived": False,
                    "cloaking": False
                },
                headers={
                    "accept": "application/json",
                    "content-type": "application/json",
                    "Authorization": api_key
                },
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    short_url = data.get("shortURL") or data.get("secureShortURL")
                    if short_url:
                        logger.info(f"URL successfully shortened via short.io: {short_url}")
                        return short_url
                    else:
                        logger.error(f"short.io API didn't return shortURL. Response: {data}")
                        return None
                else:
                    text = await resp.text()
                    logger.error(f"short.io API returned status {resp.status}: {text}")
                    return None
    except Exception as e:
        logger.error(f"Error shortening URL via short.io: {e}", exc_info=True)
        return None


async def get_subscription_link_for_key(key_data: dict, app_type: str = "plain", use_redirect: bool = False) -> str | None:
    import requests
    import json
    
    host_name = key_data.get('host_name')
    if not host_name:
        logger.error(f"Не удалось получить ссылку подписки: отсутствует host_name")
        return None

    host_db_data = get_host(host_name)
    if not host_db_data:
        logger.error(f"Хост '{host_name}' не найден")
        return None

    api_token = host_db_data.get('api_token')
    if not api_token:
        logger.error(f"Для хоста '{host_name}' не указан api_token")
        return None

    base_url = host_db_data['host_url'].rstrip('/')
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json"
    }
    
    try:
        # Получаем список клиентов
        list_url = f"{base_url}/panel/api/inbounds/list"
        resp = requests.get(list_url, headers=headers, verify=False, timeout=10)
        if resp.status_code != 200:
            logger.error(f"Не удалось получить список: {resp.status_code}")
            return None
        
        inbounds_data = resp.json()
        
        # Ищем клиента по UUID или email
        client_sub_token = None
        for inbound in inbounds_data.get('obj', []):
            settings = inbound.get('settings', '{}')
            if isinstance(settings, str):
                settings = json.loads(settings)
            
            for client in settings.get('clients', []):
                if client.get('id') == key_data['xui_client_uuid'] or client.get('email') == key_data.get('key_email'):
                    client_sub_token = client.get('subId') or client.get('subscription')
                    break
            if client_sub_token:
                break
        
        if not client_sub_token:
            # Если не нашли токен, возвращаем обычную ссылку
            domain = get_setting("domain") or host_db_data['host_url']
            domain = domain.rstrip('/')
            return f"{domain}:8080/sub/{key_data['xui_client_uuid']}?format=v2ray"
        
        # Формируем полную ссылку с токеном подписки
        sub_url = host_db_data.get('subscription_url', '')
        if sub_url:
            subscription_link = f"{sub_url.rstrip('/')}/{client_sub_token}"
        else:
            domain = get_setting("domain") or host_db_data['host_url']
            from urllib.parse import urlparse
            parsed = urlparse(domain)
            clean_domain = f"{parsed.scheme}://{parsed.netloc.split(':')[0]}"
            subscription_link = f"{clean_domain}:8080/{client_sub_token}"
        
        # Если нужно сократить через short.io
        if use_redirect:
            shortened = await shorten_url_via_shortio(subscription_link)
            if shortened:
                return shortened
        
        return subscription_link
        
    except Exception as e:
        logger.error(f"Ошибка получения ссылки подписки: {e}", exc_info=True)
        return None


def update_or_create_client_on_panel(api, inbound_ids, email: str, days_to_add: int | None = None, target_expiry_ms: int | None = None) -> tuple[str | None, int | None, str | None]:
    """
    Создание/обновление ОДНОГО клиента, привязанного к НЕСКОЛЬКИМ inbound'ам.
    Возвращает (client_uuid, expiry_ms, subId).
    """
    import requests
    import secrets
    from datetime import datetime, timedelta

    if isinstance(inbound_ids, int):
        inbound_ids = [inbound_ids]
    inbound_ids = [int(i) for i in inbound_ids if str(i).strip().isdigit()]
    if not inbound_ids:
        logger.error("update_or_create_client_on_panel: пустой список inbound_ids")
        return None, None, None

    base_url = api.base_url.rstrip('/')
    headers = {
        "Authorization": f"Bearer {api.api_token}",
        "Content-Type": "application/json"
    }

    try:
        # 1. Проверяем, есть ли уже клиент с таким email
        get_url = f"{base_url}/panel/api/clients/get/{email}"
        resp = requests.get(get_url, headers=headers, verify=False, timeout=10)

        existing_client = None
        if resp.status_code == 200:
            data = resp.json()
            if data.get('success') and data.get('obj'):
                existing_client = data['obj'].get('client')

        # 2. Считаем новую дату истечения
        if target_expiry_ms is not None:
            new_expiry_ms = int(target_expiry_ms)
        else:
            if days_to_add is None:
                raise ValueError("Either days_to_add or target_expiry_ms must be provided")
            if existing_client:
                current_expiry = existing_client.get('expiryTime', 0)
                if current_expiry > int(datetime.now().timestamp() * 1000):
                    current_expiry_dt = datetime.fromtimestamp(current_expiry / 1000)
                    new_expiry_dt = current_expiry_dt + timedelta(days=days_to_add)
                else:
                    new_expiry_dt = datetime.now() + timedelta(days=days_to_add)
            else:
                new_expiry_dt = datetime.now() + timedelta(days=days_to_add)
            new_expiry_ms = int(new_expiry_dt.timestamp() * 1000)

        # 3. UUID и subId
        if existing_client:
            client_uuid = existing_client.get('uuid') or str(uuid.uuid4())
            client_sub_token = existing_client.get('subId') or secrets.token_hex(12)
        else:
            client_uuid = str(uuid.uuid4())
            client_sub_token = secrets.token_hex(12)

        # 4. Создание или обновление с полным списком inbound'ов
        if existing_client:
            update_payload = {
                "email": email,
                "uuid": client_uuid,
                "subId": client_sub_token,
                "totalGB": existing_client.get('totalGB', 0),
                "expiryTime": new_expiry_ms,
                "tgId": existing_client.get('tgId', 0),
                "limitIp": existing_client.get('limitIp', 0),
                "enable": True,
                "inboundIds": inbound_ids
            }
            update_url = f"{base_url}/panel/api/clients/update/{email}"
            resp = requests.post(update_url, headers=headers, json=update_payload, verify=False, timeout=10)
            if resp.status_code not in (200, 201):
                logger.error(f"Ошибка обновления клиента: {resp.status_code} - {resp.text}")
                return None, None, None
        else:
            add_payload = {
                "client": {
                    "email": email,
                    "uuid": client_uuid,
                    "subId": client_sub_token,
                    "totalGB": 0,
                    "expiryTime": new_expiry_ms,
                    "tgId": 0,
                    "limitIp": 0,
                    "enable": True
                },
                "inboundIds": inbound_ids
            }
            add_url = f"{base_url}/panel/api/clients/add"
            resp = requests.post(add_url, headers=headers, json=add_payload, verify=False, timeout=10)
            if resp.status_code not in (200, 201):
                logger.error(f"Ошибка создания клиента: {resp.status_code} - {resp.text}")
                return None, None, None

        return client_uuid, new_expiry_ms, client_sub_token

    except Exception as e:
        logger.error(f"Ошибка в update_or_create_client_on_panel: {e}", exc_info=True)
        return None, None, None

async def create_or_update_key_on_host(host_name: str, email: str, days_to_add: int | None = None, expiry_timestamp_ms: int | None = None) -> Dict | None:
    host_data = get_host(host_name)
    if not host_data:
        logger.error(f"Сбой рабочего процесса: Хост '{host_name}' не найден в базе данных.")
        return None

    api_token = host_data.get('api_token')
    if not api_token:
        logger.error(f"Для хоста '{host_name}' не указан api_token")
        return None

    # Список inbound'ов: из host_inbound_ids или fallback на host_inbound_id
    host_inbound_ids_raw = (host_data.get('host_inbound_ids') or '').strip()
    if host_inbound_ids_raw:
        inbound_ids = [int(x.strip()) for x in host_inbound_ids_raw.split(',') if x.strip().isdigit()]
    else:
        inbound_ids = [host_data['host_inbound_id']]
    if not inbound_ids:
        inbound_ids = [host_data['host_inbound_id']]

    api, first_inbound = login_to_host(
        host_url=host_data['host_url'],
        api_token=api_token,
        inbound_id=inbound_ids[0]
    )
    if not api or not first_inbound:
        logger.error(f"Сбой рабочего процесса: Не удалось войти или найти inbound на хосте '{host_name}'.")
        return None

    # Создаём/обновляем ОДНОГО клиента сразу во всех inbound'ах
    client_uuid, new_expiry_ms, client_sub_token = update_or_create_client_on_panel(
        api, inbound_ids, email, days_to_add=days_to_add, target_expiry_ms=expiry_timestamp_ms
    )

    if not client_uuid:
        logger.error(f"Сбой рабочего процесса: Не удалось создать/обновить клиента '{email}' на хосте '{host_name}'.")
        return None

    connection_string = await get_subscription_link(client_uuid, host_data['host_url'], host_name, sub_token=client_sub_token)

    logger.info(f"Успешно обработан ключ для '{email}' на хосте '{host_name}'.")


    return {
        "client_uuid": client_uuid,
        "email": email,
        "expiry_timestamp_ms": new_expiry_ms,
        "connection_string": connection_string,
        "host_name": host_name
    }

async def get_key_details_from_host(key_data: dict) -> dict | None:
    import requests
    import json
    
    host_name = key_data.get('host_name')
    if not host_name:
        logger.error(f"Не удалось получить данные ключа: отсутствует host_name")
        return None

    host_db_data = get_host(host_name)
    if not host_db_data:
        logger.error(f"Хост '{host_name}' не найден")
        return None

    api_token = host_db_data.get('api_token')
    if not api_token:
        logger.error(f"Для хоста '{host_name}' не указан api_token")
        return None

    base_url = host_db_data['host_url'].rstrip('/')
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json"
    }
    
    try:
        # Используем новый эндпоинт /clients/get вместо парсинга всего списка
        email = key_data.get('key_email')
        if not email:
            email = key_data.get('email')
        
        if email:
            get_url = f"{base_url}/panel/api/clients/get/{email}"
            resp = requests.get(get_url, headers=headers, verify=False, timeout=10)
            
            if resp.status_code == 200:
                data = resp.json()
                if data.get('success') and data.get('obj'):
                    client = data['obj'].get('client')
                    if client:
                        client_sub_token = client.get('subId') or client.get('subscription')
                        sub_url = host_db_data.get('subscription_url', '')
                        if sub_url and client_sub_token:
                            connection_string = f"{sub_url.rstrip('/')}/{client_sub_token}"
                        else:
                            connection_string = await get_subscription_link(
                                key_data['xui_client_uuid'], 
                                host_db_data['host_url'], 
                                host_name
                            )
                        return {"connection_string": connection_string}
        
        # Fallback: ищем через список inbound'ов
        list_url = f"{base_url}/panel/api/inbounds/list"
        resp = requests.get(list_url, headers=headers, verify=False, timeout=10)
        if resp.status_code != 200:
            logger.error(f"Не удалось получить список: {resp.status_code}")
            return None
        
        inbounds_data = resp.json()
        
        for inbound in inbounds_data.get('obj', []):
            settings = inbound.get('settings')
            if settings is None:
                continue
            if isinstance(settings, str):
                settings = json.loads(settings)
            if not isinstance(settings, dict):
                continue
                
            for client in settings.get('clients', []):
                if client.get('id') == key_data['xui_client_uuid'] or client.get('email') == key_data.get('key_email'):
                    client_sub_token = client.get('subId') or client.get('subscription')
                    sub_url = host_db_data.get('subscription_url', '')
                    if sub_url and client_sub_token:
                        connection_string = f"{sub_url.rstrip('/')}/{client_sub_token}"
                    else:
                        connection_string = await get_subscription_link(
                            key_data['xui_client_uuid'], 
                            host_db_data['host_url'], 
                            host_name
                        )
                    return {"connection_string": connection_string}
        
        logger.warning(f"Клиент не найден на хосте '{host_name}'")
        return None
        
    except Exception as e:
        logger.error(f"Ошибка получения данных ключа: {e}", exc_info=True)
        return None

async def delete_client_on_host(host_name: str, client_email: str) -> bool:
    import requests
    import json
    
    host_data = get_host(host_name)
    if not host_data:
        logger.error(f"Не удалось удалить клиента: хост '{host_name}' не найден.")
        return False

    api_token = host_data.get('api_token')
    if not api_token:
        logger.error(f"Для хоста '{host_name}' не указан api_token")
        return False

    base_url = host_data['host_url'].rstrip('/')
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json"
    }
    
    try:
        # Пробуем удалить напрямую через новый эндпоинт /clients/del/{email}
        delete_url = f"{base_url}/panel/api/clients/del/{client_email}"
        resp = requests.post(delete_url, headers=headers, verify=False, timeout=10)
        
        if resp.status_code in (200, 201):
            logger.info(f"Клиент '{client_email}' успешно удалён через /clients/del")
            return True
        else:
            # Если не получилось, пробуем старый метод с получением UUID
            get_url = f"{base_url}/panel/api/clients/get/{client_email}"
            resp_get = requests.get(get_url, headers=headers, verify=False, timeout=10)
            
            client_uuid = None
            if resp_get.status_code == 200:
                data = resp_get.json()
                if data.get('success') and data.get('obj'):
                    client = data['obj'].get('client')
                    if client:
                        client_uuid = client.get('id')
            
            if client_uuid:
                inbound_id = host_data['host_inbound_id']
                delete_url = f"{base_url}/panel/api/inbounds/{inbound_id}/delClient/{client_uuid}"
                resp_del = requests.post(delete_url, headers=headers, verify=False, timeout=10)
                
                if resp_del.status_code in (200, 201):
                    logger.info(f"Клиент '{client_email}' успешно удалён через /delClient")
                    return True
                else:
                    logger.error(f"Ошибка удаления через /delClient: {resp_del.status_code} - {resp_del.text}")
                    return False
            else:
                logger.warning(f"Клиент с email '{client_email}' не найден в панели")
                return False
            
    except Exception as e:
        logger.error(f"Ошибка удаления клиента '{client_email}': {e}", exc_info=True)
        return False