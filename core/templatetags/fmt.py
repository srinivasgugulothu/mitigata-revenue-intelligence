from django import template

register = template.Library()


@register.filter
def crore(paise):
    """Integer paise -> '₹12.34 Cr'."""
    if paise is None or paise == "":
        return "–"
    return f"₹{int(paise) / 1e9:,.2f} Cr"


@register.filter
def pct(x):
    return "–" if x is None or x == "" else f"{float(x):.1%}"


@register.filter
def get(d, k):
    return (d or {}).get(k)
