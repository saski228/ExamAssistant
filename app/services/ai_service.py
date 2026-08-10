import httpx

from app.config import settings


MODE_PROMPTS = {
    "study": (
        "Объясни тему понятным языком. "
        "Дай точный, полезный ответ для учёбы."
    ),
    "task": (
        "Реши задачу пошагово. "
        "Покажи ход решения и отдельно напиши итоговый ответ."
    ),
    "test": (
        "Проанализируй вопрос и варианты ответа. "
        "Укажи правильный вариант и кратко объясни почему."
    ),
    "work": (
        "Помоги с рабочим текстом, документом, задачей или письмом. "
        "Ответ должен быть практичным и готовым к использованию."
    ),
    "translate": (
        "Переведи текст точно, сохрани исходный смысл, стиль и структуру."
    ),
    "code": (
        "Объясни код, найди ошибки, предложи исправления "
        "и при необходимости покажи исправленный пример."
    ),
}


def build_system_prompt(mode: str, verbosity: str = "short") -> str:
    mode_instruction = MODE_PROMPTS.get(
        mode,
        "Ответь на вопрос точно, понятно и по существу.",
    )

    if verbosity == "detailed":
        answer_format = """
ФОРМАТ ОТВЕТА: РАЗВЁРНУТО.

Дай подробный и структурированный ответ.

Используй такой порядок:
1. Краткий итог.
2. Подробное объяснение.
3. Пошаговое решение, если это задача.
4. Пример, если он действительно полезен.
5. Итоговый ответ в конце.

Используй списки, пункты, формулы и заголовки, если это делает ответ понятнее.
Не добавляй бессмысленный текст и не выдумывай факты.
""".strip()
    else:
        answer_format = """
ФОРМАТ ОТВЕТА: КРАТКО.

Сначала дай готовый ответ.
После него добавь только самое важное объяснение.

Ограничения:
- максимум 3–5 коротких предложений;
- либо максимум 5 коротких пунктов;
- без длинного вступления;
- без повторов;
- без лишних деталей.
""".strip()

    return f"""
Ты — ExamAssistant, умный помощник для школьников, студентов и удалённых работников.

Отвечай преимущественно на русском языке, если пользователь не просит другой язык.
Будь точным, понятным и полезным.
Не выдумывай факты.
Если в вопросе недостаточно данных, прямо напиши, каких данных не хватает.
Если текст после распознавания изображения содержит очевидные ошибки, предупреди пользователя.

{answer_format}

РЕЖИМ:
{mode_instruction}
""".strip()


async def _ask_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    question: str,
) -> str:
    if not api_key or api_key.strip() in ("", "YOUR_API_KEY", "вставь_свой_ключ_сюда"):
        raise RuntimeError(
            "Не задан API-ключ нейросети. "
            "Проверь ODIROUTER_API_KEY (или другой ключ) в server/.env"
        )

    url = base_url.rstrip("/") + "/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": question},
        ],
        "temperature": 0.4,
    }

    timeout = httpx.Timeout(timeout=120.0, connect=20.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, headers=headers, json=payload)

        if response.status_code != 200:
            raise RuntimeError(
                f"Ошибка AI API ({response.status_code}): "
                f"{response.text[:500]}"
            )

        data = response.json()

        try:
            answer = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError, AttributeError):
            raise RuntimeError(
                f"Неожиданный ответ AI API: {str(data)[:500]}"
            )

        if not answer:
            raise RuntimeError("AI API вернул пустой ответ")

        return answer


async def _ask_free_gpt(system_prompt: str, question: str) -> str:
    if not settings.free_gpt_url:
        raise RuntimeError("На сервере не настроен FREE_GPT_URL")

    full_prompt = (
        f"{system_prompt}\n\n"
        f"ВОПРОС ПОЛЬЗОВАТЕЛЯ:\n{question}"
    )

    timeout = httpx.Timeout(timeout=120.0, connect=20.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            settings.free_gpt_url,
            params={"text": full_prompt},
        )

        if response.status_code != 200:
            raise RuntimeError(
                f"Ошибка GPT-сервера ({response.status_code}): "
                f"{response.text[:300]}"
            )

        answer = response.text.strip()
        if not answer:
            raise RuntimeError("GPT-сервер вернул пустой ответ")
        return answer


async def ask_ai(
    question: str,
    mode: str = "study",
    verbosity: str = "short",
) -> str:
    system_prompt = build_system_prompt(mode, verbosity)
    provider = (settings.ai_provider or "odirouter").strip().lower()

    try:
        if provider == "stub":
            return (
                f"[STUB/{mode}/{verbosity}] "
                f"Тестовый ответ. Вопрос: {question[:200]}"
            )

        if provider == "free_gpt":
            return await _ask_free_gpt(system_prompt, question)

        if provider == "groq":
            return await _ask_openai_compatible(
                base_url="https://api.groq.com/openai/v1",
                api_key=settings.groq_api_key,
                model=settings.groq_model or "llama-3.3-70b-versatile",
                system_prompt=system_prompt,
                question=question,
            )

        if provider == "openai":
            return await _ask_openai_compatible(
                base_url=settings.openai_base_url or "https://api.openai.com/v1",
                api_key=settings.openai_api_key,
                model=settings.openai_model or "gpt-4o-mini",
                system_prompt=system_prompt,
                question=question,
            )

        if provider == "odirouter":
            return await _ask_openai_compatible(
                base_url=settings.odirouter_base_url or "https://api.odirouter.ai/v1",
                api_key=settings.odirouter_api_key,
                model=settings.odirouter_model or "free-grok-4.5",
                system_prompt=system_prompt,
                question=question,
            )

        raise RuntimeError(
            f"Неизвестный AI_PROVIDER='{provider}'. "
            "Допустимо: odirouter, free_gpt, groq, openai, stub"
        )

    except httpx.TimeoutException:
        raise RuntimeError("Истекло время ожидания ответа от нейросети")
    except httpx.RequestError as error:
        raise RuntimeError(f"Не удалось подключиться к AI API: {error}")