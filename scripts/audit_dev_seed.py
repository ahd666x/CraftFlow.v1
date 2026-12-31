# -*- coding: utf-8 -*-
"""اجرای عملیاتی برای ممیزی r67: بذر DB dev برای راستی‌آزمایی مرورگر.

خارج از تست‌های واحد — فقط برای سرور آزمایشی:
    python scripts/audit_dev_seed.py <data_dir>
"""
import sys
from pathlib import Path

data_dir = Path(sys.argv[1])
data_dir.mkdir(parents=True, exist_ok=True)
(data_dir / 'db').mkdir(exist_ok=True)

import django
import os
os.environ['DJANGO_SETTINGS_MODULE'] = 'selvi.settings'
os.environ['SELVI_DATA_DIR'] = str(data_dir)
django.setup()

from django.core.management import call_command
call_command('migrate', verbosity=0)

FIX = Path('product/tests/fixtures/drill')
arc = data_dir / 'dr_archive'
arc.mkdir(exist_ok=True)
for f in FIX.glob('dayan32/*.scx'):
    (arc / f.name).write_bytes(f.read_bytes())

from django.contrib.auth.models import User
from product.models import Product, ProductCategory, Part
from product.cut_import import materialize_cutlists, parse_cutlist
User.objects.filter(username='audit_admin').delete()
User.objects.create_superuser('audit_admin', 'a@b.c', 'audit-pass-123')

Product.objects.filter(slug='audit-live').delete()
ProductCategory.objects.all().delete()
cat = ProductCategory.objects.create(name='ممیزی')
p = Product.objects.create(name='کمد ممیزی', category=cat, slug='audit-live')
cls = []
for name in ('melamin.CUT', '3mm.CUT'):
    r = parse_cutlist(name, (FIX / 'dayan32' / name).read_bytes())
    cls.extend(r if isinstance(r, list) else [r])
materialize_cutlists(p, cls)
Part.objects.filter(productbom__product=p).update(routing_code='dr.pvc')

from geometry.services import (approve_revision, bootstrap_product_blueprint,
                                draft_revision)
bootstrap_product_blueprint(p)
# بوت‌استرپ آیتم‌های proposed دارد (سوراخ‌های مش/کپی‌های مفقود) — تأیید
# بدون دلیل اورراید ممکن نیست و RevisionError می‌دهد (A4 بازبینی مرورگر)؛
# بذر dev با دلیل صریح چشم‌پوشی می‌کند (رویداد در ApprovalEvent ثبت می‌شود).
approve_revision(p, draft_revision(p),
                 override_reason='بذر dev ممیزی مرورگر — آیتم‌های '
                                 'پیشنهادیٔ بوت‌استرپ بازبینی‌شده تلقی شدند')
print('SEEDED product', p.pk, 'admin=audit_admin')
