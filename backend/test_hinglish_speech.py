from modules.hinglish_speech import speech_runs


def test_roman_hindi_and_english_terms_use_separate_pronunciation():
    runs = speech_runs('Main tumhare liye YouTube par sad songs search kar rahi hoon.')
    assert any(lang == 'hi' and 'मैं' in text for lang, text in runs)
    assert any(lang == 'en-us' and 'YouTube' in text for lang, text in runs)
    assert any(lang == 'en-us' and 'sad songs search' in text for lang, text in runs)
    assert 'कर रही हूँ' in ''.join(text for _, text in runs)


def test_plain_english_is_not_transliterated():
    text = 'Use the main menu. Do this for me. Is the sun out?'
    assert speech_runs(text) == [['en-us', text]]


def test_devanagari_mixed_english_keeps_english_pronunciation():
    runs = speech_runs('मैं Chrome में website बना रही हूँ।')
    assert ['en-us', 'Chrome '] in runs
    assert ['en-us', 'website '] in runs
    assert runs[-1][0] == 'hi'


def test_acronyms_and_brand_names_remain_english():
    runs = speech_runs('API aur CPU dono check kar rahi hoon.')
    assert any(lang == 'en-us' and 'API' in text for lang, text in runs)
    assert any(lang == 'en-us' and 'CPU' in text for lang, text in runs)


def test_speech_normalization_does_not_mutate_reply():
    text = '**Main** tumhari madad kar sakti hoon.'
    assert '**' not in ''.join(part for _, part in speech_runs(text))
    assert text.startswith('**Main**')

def test_spoken_text_skips_whole_emoji_sequences():
    from modules.hinglish_speech import spoken_text
    assert spoken_text('😊 Kaise ho 😊?') == 'Kaise ho?'
    assert spoken_text('हाय👩🏽‍💻Nova! 🇮🇳') == 'हाय Nova!'
    assert spoken_text('❤️ 👍🏽 1️⃣!') == ''
    assert spoken_text('₹500 mein 2 notes.') == '₹500 mein 2 notes.'
