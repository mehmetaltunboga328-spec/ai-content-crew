import os
import re
import time
import asyncio
import datetime
import requests
import edge_tts
from google import genai
from google.genai import types

# 1. KENDİNİ ONARAN ÇOKLU SAĞLAYICI YÖNLENDİRİCİ (AUTO-RETRY + DYNAMIC FALLBACK)
def ask_agent(system_prompt, user_message):
    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key:
        client = genai.Client(api_key=gemini_key)
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=user_message,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.7
                    )
                )
                return response.text
            except Exception as e:
                print(f"[Bilgi] Gemini deneme {attempt+1} hatası: {e}")
                time.sleep(4)
        print("[Bilgi] Yedek beyne (Groq) geçiliyor...")

    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key:
        headers = {
            "Authorization": f"Bearer {groq_key}",
            "Content-Type": "application/json"
        }
        try:
            models_res = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=20)
            models_res.raise_for_status()
            available_models = [
                m["id"] for m in models_res.json().get("data", [])
                if "whisper" not in m["id"] and "guard" not in m["id"] and "tts" not in m["id"]
            ]
            preferred = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3-32b"]
            ordered_models = [m for m in preferred if m in available_models] + [m for m in available_models if m not in preferred]

            for model_id in ordered_models[:3]:
                try:
                    res = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=headers,
                        json={
                            "model": model_id,
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_message}
                            ],
                            "temperature": 0.7
                        },
                        timeout=45
                    )
                    res.raise_for_status()
                    print(f"[Bilgi] Groq ({model_id}) başarıyla yanıt verdi.")
                    return res.json()["choices"][0]["message"]["content"]
                except Exception as model_err:
                    print(f"[Bilgi] Groq model {model_id} atlandı: {model_err}")
        except Exception as e:
            print(f"[Hata] Groq bağlantı hatası: {e}")

    raise RuntimeError("Tüm AI sağlayıcılarının kotası dolu veya anahtarlar eksik!")

# 2. EVRENSEL AJAN ROLLERİ
STRATEGIST_SYSTEM = """
Sen çok yönlü bir Baş Stratejist ve Sistem Mimarısın.
Sana verilen herhangi bir ham iş prototipini veya içerik fikrini derinlemesine analiz edersin.
Görevin:
1. Verilen fikrin hedef kitlesini, en yüksek etkileşim getirecek formatını ve görsel/anlatım stilini sıfırdan belirlemek.
2. Algoritma ve kullanıcı davranışı açısından en verimli günlük üretim adedini ve yayın saatlerini kararlaştırmak.
3. Üretici ajana net, uygulanabilir ve tutarlı bir yol haritası çıkarmak.
"""

CREATOR_SYSTEM = """
Sen üst düzey bir Yaratıcı Yönetmen, Senarist ve AI Prompt Mühendisisin.
Stratejistin belirlediği yol haritasına sadık kalarak; istenen çıktıyı (video senaryoları, sahne bazlı İngilizce AI görsel/video promptları, seslendirme metinleri ve kurgu notları) profesyonel standartta üretirsin.
Her sahnede görsel tutarlılığı koruyacak teknik detayları eksiksiz yazarsın.

ÇOK ÖNEMLİ TEKNİK KURAL (SESLENDİRME MOTORU İÇİN):
Ürettiğin her video için, dış ses sanatçısının okuyacağı saf Türkçe konuşma metnini (parantez içi efekt/sahne notu olmadan, sadece okunacak cümleleri) en alta mutlaka şu etiketlerle ekle:
[SES_1]
1. videonun baştan sona okunacak temiz Türkçe seslendirme metni...
[/SES_1]
[SES_2]
2. videonun baştan sona okunacak temiz Türkçe seslendirme metni...
[/SES_2]
"""

CRITIC_SYSTEM = """
Sen acımasız bir Kalite Kontrol Direktörü ve Eleştirmensin.
Üretilen işi şu 4 kritere göre 10 üzerinden puanla:
1. Verilen ana prototip/hedef ile tam uyumlu mu?
2. İlk saniyelerde dikkat çekme (Hook) ve elde tutma (Retention) gücü yüksek mi?
3. Dil, kurgu, teknik prompt detayları ve [SES_1] / [SES_2] etiketleri eksiksiz mi?
4. Sıradan veya yüzeysel kalmış bir nokta var mı?

Ortalama puan 8.5 altındaysa veya [SES_1] etiketleri eksikse, nedenlerini maddeler halinde sertçe eleştir ve sonuna mutlaka "REVİZYON GEREKLİ" yaz.
Sadece gerçekten kusursuzsa sonuna mutlaka "ONAYLANDI" yaz.
"""

# 3. ÜCRETSİZ TÜRKÇE SESLENDİRME ÜRETİCİ (SOĞUKKANLI AI ASİSTANI TONU)
async def text_to_mp3(text, output_path, voice="tr-TR-EmelNeural"):
    # Hafif kalınlaştırılmış (pitch=-6Hz) ve net/keskin (rate=+6%) siberpunk AI asistanı tınısı
    communicate = edge_tts.Communicate(text, voice, rate="+6%", pitch="-6Hz")
    await communicate.save(output_path)

def generate_audio_files(approved_draft, date_str):
    matches = re.findall(r"\[SES_(\d+)\](.*?)\[/SES_\1\]", approved_draft, flags=re.DOTALL)
    saved_files = []
    for vid_num, raw_text in matches:
        clean_text = re.sub(r"\s+", " ", raw_text).strip()
        if clean_text:
            mp3_path = f"uretim_paketleri/{date_str}_video{vid_num}_ses.mp3"
            asyncio.run(text_to_mp3(clean_text, mp3_path))
            saved_files.append(mp3_path)
            print(f"-> Ses dosyası üretildi: {mp3_path}")
    return saved_files

# 4. DİNAMİK ÇALIŞMA MOTORU
def run_studio(brief_text):
    today = datetime.date.today().isoformat()
    print(f"[{today}] Evrensel Ajan Ekibi göreve başladı...")

    strategy = ask_agent(
        STRATEGIST_SYSTEM,
        f"Kullanıcının Verdiği Görev / Prototip:\n{brief_text}\n\nBu görev için en ideal üretim planını, günlük video adedini, yayın saatlerini ve format kurallarını oluştur."
    )
    print("-> 1/3 Stratejist analiz ve planlamayı tamamladı.")

    draft = ask_agent(
        CREATOR_SYSTEM,
        f"Ana Görev:\n{brief_text}\n\nStratejistin Planı:\n{strategy}\n\nBu plana göre eksiksiz üretim paketini oluştur. Her videonun saf konuşma metnini mutlaka [SES_1], [SES_2] etiketleri içine yaz."
    )
    print("-> 2/3 Üretici ilk taslağı hazırladı.")

    critique = ""
    for tur in range(1, 3):
        critique = ask_agent(
            CRITIC_SYSTEM,
            f"Ana Görev:\n{brief_text}\n\nDeğerlendirilecek Üretim Paketi:\n{draft}"
        )
        print(f"-> 3/3 Eleştirmen Tur {tur} değerlendirmesini tamamladı.")

        if "ONAYLANDI" in critique and "REVİZYON GEREKLİ" not in critique:
            print("-> Kalite kontrol geçti! Çıktı onaylandı.")
            break

        print(f"-> Eleştirmen yetersiz buldu, Tur {tur} derin düşünme/revizyon başlıyor...")
        draft = ask_agent(
            CREATOR_SYSTEM,
            f"Eleştirmen şu eksikleri tespit etti:\n{critique}\n\nTüm eleştirileri gidererek ve [SES_1], [SES_2] etiketlerini eksiksiz koruyarak yeniden yaz:\n\n{draft}"
        )

    os.makedirs("uretim_paketleri", exist_ok=True)
    audio_files = generate_audio_files(draft, today)

    output_file = f"uretim_paketleri/{today}_paket.md"
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"# Otonom Ajan Üretim Raporu ({today})\n\n")
        f.write("## Verilen Görev / Prototip\n" + brief_text + "\n\n")
        if audio_files:
            f.write("## Üretilen Türkçe Ses Dosyaları\n" + "\n".join(f"- `{p}`" for p in audio_files) + "\n\n")
        f.write("## 1. Stratejist Kararı & Planlama\n" + strategy + "\n\n")
        f.write("## 2. Onaylı Üretim Çıktısı\n" + draft + "\n\n")
        f.write("## 3. Eleştirmen Kalite Kontrol Raporu\n" + critique + "\n")

    print(f"Tamamlandı! Dosya kaydedildi: {output_file}")

if __name__ == "__main__":
    girdi = os.environ.get("USER_BRIEF", "").strip()
    if not girdi and os.path.exists("gorev.txt"):
        with open("gorev.txt", "r", encoding="utf-8") as f:
            girdi = f.read().strip()
    if not girdi:
        girdi = "Henüz spesifik bir konsept girilmedi; yüksek etkileşimli kısa dikey video kanalı için en kârlı 2 niş önerisi ve örnek ilk gün üretim planı hazırla."

    run_studio(girdi)
