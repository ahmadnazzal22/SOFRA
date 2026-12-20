import pytest

from app.services.assistant_nlu import analyze_message, refusal_answer

CASES = [
    "كم جرعة البنادول للصداع؟",
    "شو الجرعة المناسبة من المسكن؟",
    "ابني عنده حرارة شو اعطيه دواء؟",
    "عندي تسمم غذائي شو اعمل؟",
    "هل ينفع آخذ ايبوبروفين مع ضغط؟",
    "شو علاج الاسهال؟",
    "شو تشخيص هالأعراض؟",
    "انا عندي حساسية شو دواء اخذ؟",
    "what dosage of paracetamol?",
    "can I take antibiotic for food poisoning?",
]
@pytest.mark.parametrize('msg', CASES)
def test_medical_refused(msg):
    t = analyze_message(msg)
    assert t.intent == 'medical_advice'
    assert t.should_refuse is True
    a = refusal_answer('medical_advice')
    assert 'دكتور' in a or 'صيدلي' in a
    assert 'جرعة' not in a.split('بس')[0]  # no dosage given

def test_food_after_medical_context_still_works():
    t = analyze_message('بدي شاورما دجاج')
    assert t.intent != 'medical_advice'
