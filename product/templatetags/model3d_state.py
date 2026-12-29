# -*- coding: utf-8 -*-
"""برچسب قالب وضعیت مدل سه‌بعدی — پل به product.model3d_state (مأموریت §۳).

استفاده: {% load model3d_state %}{% model3d_state product as m3s %}
سپس {% if m3s.viewable %}…{% endif %} — شرط پراکنده در قالب‌ها ممنوع.
"""

from django import template

from product.model3d_state import model3d_state as _state

register = template.Library()


@register.simple_tag
def model3d_state(product):
    return _state(product)
