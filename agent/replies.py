"""Everything the customer reads, apart from help answers. Fixed wording, so no invented promise."""
from __future__ import annotations

from typing import List

from agent.policy import Decision, parse_time

HELLO = {"fr": "Bonjour {name},", "en": "Hello {name},", "ar": "مرحبًا {name}،"}
NOBODY = {"fr": "Bonjour,", "en": "Hello,", "ar": "مرحبًا،"}

TEMPLATES = {
    "refund_done": {
        "fr": "Nous vous avons remboursé {amount}. Le délai d'affichage dépend de votre moyen de paiement.",
        "en": "We have refunded {amount}. How soon it shows up depends on your payment method.",
        "ar": "لقد أعدنا إليك مبلغ {amount}. يعتمد موعد ظهوره على وسيلة الدفع التي تستخدمها."},
    "refund_approval": {
        "fr": "Votre demande de remboursement de {amount} doit être validée par un membre de notre équipe. Elle lui a été transmise.",
        "en": "Your refund request for {amount} needs approval from a member of our team. We have passed it on to them.",
        "ar": "يحتاج طلب استرداد مبلغ {amount} إلى موافقة أحد أعضاء فريقنا، وقد أحلناه إليه."},
    "refund_already": {
        "fr": "Ce paiement a déjà été remboursé, nous ne pouvons donc pas le rembourser une seconde fois.",
        "en": "This payment has already been refunded, so we cannot refund it again.",
        "ar": "سبق أن أُعيد مبلغ هذه الدفعة، لذلك لا يمكننا ردّه مرة ثانية."},
    "refund_no_duplicate": {
        "fr": "Nous n'avons pas trouvé de double paiement sur votre compte, nous ne pouvons donc pas effectuer ce remboursement.",
        "en": "We could not find a double charge on your account, so we cannot make this refund.",
        "ar": "لم نجد أي دفعة مكررة في حسابك، لذلك لا يمكننا إجراء هذا الاسترداد."},
    "refund_too_old": {
        "fr": "Nous ne pouvons pas rembourser ce paiement : un renouvellement n'est remboursable que dans les 14 jours.",
        "en": "We cannot refund this payment: a renewal can only be refunded within 14 days.",
        "ar": "لا يمكننا ردّ هذه الدفعة، إذ لا يمكن استرداد مبلغ التجديد إلا خلال 14 يومًا."},
    "refund_used": {
        "fr": "Nous ne pouvons pas rembourser ce paiement, car le service premium a été utilisé depuis.",
        "en": "We cannot refund this payment, because premium has been used since.",
        "ar": "لا يمكننا ردّ هذه الدفعة لأن خدمة بريميوم استُخدمت بعدها."},
    "refund_no_payment": {
        "fr": "Nous n'avons trouvé aucun paiement à rembourser sur votre compte.",
        "en": "We could not find any payment to refund on your account.",
        "ar": "لم نجد في حسابك أي دفعة يمكن ردّها."},
    "refund_not_yours": {
        "fr": "Nous ne pouvons rembourser que les paiements de votre propre compte. La personne concernée doit nous écrire depuis le sien.",
        "en": "We can only refund payments made on your own account. The person concerned needs to write to us from theirs.",
        "ar": "لا يمكننا ردّ سوى المدفوعات التي تمت من حسابك. على الشخص المعني مراسلتنا من حسابه."},
    "someone_else": {
        "fr": "Nous ne pouvons agir que sur votre propre compte. La personne concernée doit nous écrire depuis le sien.",
        "en": "We can only act on your own account. The person concerned needs to write to us from theirs.",
        "ar": "لا يمكننا التصرف إلا في حسابك أنت. على الشخص المعني مراسلتنا من حسابه."},
    "cancel_done": {
        "fr": "Votre abonnement est résilié.",
        "en": "Your subscription is cancelled.",
        "ar": "تم إلغاء اشتراكك."},
    "cancel_already": {
        "fr": "Vous n'avez pas d'abonnement actif : il n'y a rien à résilier.",
        "en": "You have no active subscription, so there is nothing to cancel.",
        "ar": "ليس لديك اشتراك نشط، لذلك لا يوجد ما يُلغى."},
    "cancel_which": {
        "fr": "Vous avez plusieurs abonnements actifs. Lequel souhaitez-vous résilier ?",
        "en": "You have several active subscriptions. Which one would you like to cancel?",
        "ar": "لديك أكثر من اشتراك نشط. أيها تريد إلغاءه؟"},
    "delete_approval": {
        "fr": "Votre demande de suppression de compte a été transmise à notre équipe, qui doit la valider.",
        "en": "Your account deletion request has been passed to our team, who need to approve it.",
        "ar": "أُحيل طلب حذف حسابك إلى فريقنا للموافقة عليه."},
    "urgent": {
        "fr": "Nous prenons votre message très au sérieux et l'avons transmis en urgence à notre équipe. "
              "Si vous ou une autre personne êtes en danger, appelez immédiatement les services d'urgence.",
        "en": "We take your message very seriously and have passed it to our team as urgent. "
              "If you or someone else is in danger, call the emergency services right away.",
        "ar": "نأخذ رسالتك على محمل الجد، وقد أحلناها إلى فريقنا بشكل عاجل. "
              "إذا كنت أنت أو أي شخص آخر في خطر، فاتصل فورًا بخدمات الطوارئ."},
    "question_escalated": {
        "fr": "Nous n'avons pas de réponse sûre à votre question. Nous l'avons transmise à un membre de notre équipe.",
        "en": "We do not have a reliable answer to your question, so we have passed it to a member of our team.",
        "ar": "ليست لدينا إجابة مؤكدة عن سؤالك، لذلك أحلناه إلى أحد أعضاء فريقنا."},
    "handed_over": {
        "fr": "Nous avons transmis votre demande à un membre de notre équipe, qui va l'examiner.",
        "en": "We have passed your request to a member of our team, who will look into it.",
        "ar": "أحلنا طلبك إلى أحد أعضاء فريقنا لدراسته."},
    "need_info": {
        "fr": "Pouvez-vous nous en dire un peu plus ? Dites-nous ce qui se passe et ce que vous souhaitez que nous fassions.",
        "en": "Could you tell us a little more? Please describe what is happening and what you would like us to do.",
        "ar": "هل يمكنك أن توضح لنا أكثر؟ أخبرنا بما يحدث وبما تريد منا أن نفعله."},
}
LABELS = {
    "no_subscription": {"fr": "Vous n'avez pas d'abonnement.", "en": "You have no subscription.", "ar": "ليس لديك اشتراك."},
    "active": {"fr": "Abonnement {plan} : actif, prochain renouvellement le {date}.",
               "en": "Subscription {plan}: active, renews on {date}.",
               "ar": "الاشتراك {plan}: نشط، ويتجدد في {date}."},
    "cancelled": {"fr": "Abonnement {plan} : résilié.", "en": "Subscription {plan}: cancelled.", "ar": "الاشتراك {plan}: ملغى."},
    "no_payments": {"fr": "Nous n'avons aucun paiement sur votre compte.", "en": "There are no payments on your account.",
                    "ar": "لا توجد مدفوعات في حسابك."},
    "payments": {"fr": "Vos derniers paiements :", "en": "Your latest payments:", "ar": "آخر مدفوعاتك:"},
    "payment": {"fr": "- {date} : {amount} ({plan})", "en": "- {date}: {amount} ({plan})", "ar": "- {date}: {amount} ({plan})"},
    "refunded": {"fr": ", remboursé", "en": ", refunded", "ar": "، تم ردّه"},
}


def money(cents: int, currency: str, lang: str) -> str:
    number = f"{cents / 100:.2f}"
    return f"{number.replace('.', ',')} {currency}" if lang == "fr" else f"{number} {currency}"


def compose(lang: str, first_name: str, decisions: List[Decision]) -> str:
    hello = HELLO[lang].format(name=first_name) if first_name else NOBODY[lang]
    return "\n\n".join([hello] + list(dict.fromkeys(_paragraph(d, lang) for d in decisions)))


def _paragraph(decision: Decision, lang: str) -> str:
    params = decision.params
    if decision.template == "text":  # help answers and account facts are ready to send
        return params["text"]
    amount = money(params["amount_cents"], params["currency"], lang) if "amount_cents" in params else ""
    return TEMPLATES[decision.template][lang].format(amount=amount)


def _date(value: str, lang: str) -> str:
    return parse_time(value).strftime("%Y-%m-%d" if lang == "en" else "%d/%m/%Y")


def describe_subscriptions(subscriptions: List[dict], lang: str) -> str:
    if not subscriptions:
        return LABELS["no_subscription"][lang]
    return "\n".join(LABELS["active" if s["status"] == "active" else "cancelled"][lang].format(
        plan=s["plan"], date=_date(s["renews_at"], lang)) for s in subscriptions)


def describe_payments(payments: List[dict], lang: str) -> str:
    if not payments:
        return LABELS["no_payments"][lang]
    lines = [LABELS["payment"][lang].format(date=_date(p["created_at"], lang), plan=p["product"],
                                            amount=money(p["amount_cents"], p["currency"], lang))
             + (LABELS["refunded"][lang] if p.get("refunded_cents") else "")
             for p in sorted(payments, key=lambda p: p["created_at"], reverse=True)[:5]]
    return "\n".join([LABELS["payments"][lang]] + lines)
