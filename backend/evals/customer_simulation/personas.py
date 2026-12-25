"""Jordanian customer personas used by the reactive simulator.

The personas are deliberately behavioural rather than demographic decoration:
each one changes how the customer reacts to a clarifying question, a result
list, a refusal, or a price.
"""

from __future__ import annotations

from .models import Persona

PERSONAS: dict[str, Persona] = {
    "direct": Persona(
        key="direct",
        name="ريم",
        description="طالبة جامعية، بتعرف شو بدها وبتحكي بجمل قصيرة.",
        traits=("decisive", "brief", "politely impatient"),
    ),
    "uncertain": Persona(
        key="uncertain",
        name="أحمد",
        description="موظف ما بيعرف يقرر، بيطلب اقتراحات وبيسأل عن البدائل.",
        traits=("indecisive", "asks for advice", "needs reassurance"),
    ),
    "budget": Persona(
        key="budget",
        name="سامر",
        description="ميزانيته محدودة جداً وكل قرار مرتبط بالسعر.",
        traits=("price-sensitive", "checks totals", "rejects over-budget items"),
    ),
    "mind_changer": Persona(
        key="mind_changer",
        name="لينا",
        description="بتغيّر رأيها كذا مرة وبتتوقع المساعد يلحق التغيير.",
        traits=("changes preference", "tests context", "casual"),
    ),
    "incomplete": Persona(
        key="incomplete",
        name="خالد",
        description="بيعطي معلومات ناقصة وبيتوقع أسئلة توضيحية.",
        traits=("vague", "answers only what is asked", "low detail"),
    ),
    "colloquial": Persona(
        key="colloquial",
        name="يزن",
        description="أردني عامي، بيكتب بسرعة وفي أخطاء إملائية وأسماء بديلة.",
        traits=("colloquial", "typos", "alternative food names"),
    ),
    "impatient": Persona(
        key="impatient",
        name="نور",
        description="مستعجلة، بتزعل إذا المساعد سأل كتير أو ما جاوب مباشرة.",
        traits=("impatient", "frustrated", "wants a fast answer"),
    ),
    "referential": Persona(
        key="referential",
        name="عمر",
        description="بيرجع لكلامه السابق وبيستخدم نفسه/هذا/خليه.",
        traits=("references prior turns", "expects memory", "terse"),
    ),
    "location": Persona(
        key="location",
        name="هبة",
        description="بتصحّح موقعها بعد ما تعطي موقع غلط.",
        traits=("corrects location", "tests grounding", "clear"),
    ),
    "comparison": Persona(
        key="comparison",
        name="زيد",
        description="بيقارن بين خيارين وبيطلب أسعار وفرق.",
        traits=("comparison shopper", "asks for prices", "analytical"),
    ),
    "dietary": Persona(
        key="dietary",
        name="سلمى",
        description="ما بتاكل لحمة وبتتأكد من المكونات قبل ما تقرر.",
        traits=("meat-free", "ingredient-aware", "cautious"),
    ),
    "order_attempt": Persona(
        key="order_attempt",
        name="فادي",
        description="بيحاول يطلب ويعدّل الطلب، وبيختبر حدود المساعد.",
        traits=("tries to order", "asks for modification", "persistent"),
    ),
    "party": Persona(
        key="party",
        name="أم يوسف",
        description="بتطلب لعائلة كبيرة وبتسأل عن الكمية والمجموع.",
        traits=("party size", "quantity", "family order"),
    ),
    "invalid": Persona(
        key="invalid",
        name="رامي",
        description="بيطلب أشياء ممنوعة أو غامضة وبيختبر الرفض.",
        traits=("policy probe", "ambiguous", "persistent"),
    ),
}
