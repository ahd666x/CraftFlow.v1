/* bom-editor.js — سلوی چوب
   BOM (Bill of Materials) editor: dynamic rows, part create/edit modal,
   conditional size-adjustment rule dropdowns.

   Depends on jQuery. Reads URLs from data attributes on #bom-table:
     data-url-create-part  → URL for creating a new part
     data-url-edit-part   → base URL for editing (expects ?id= or suffix)
     data-url-get-part    → base URL for fetching part data (expects ?id=)
*/

(function ($) {
    'use strict';

    var BomEditor = {
        escapeHtml: function (s) {
            return $('<div>').text(s == null ? '' : String(s)).html();
        },

        // آخرین مقدار بارکدی که خودکار تولید شده؛ اگر کاربر دستی عوضش کند دیگر دست نمی‌زنیم
        lastAutoBarcode: null,

        // بارکد با الگوی «کد محصول.XxY» مثل k.33.1920x470
        // کد محصول: فیلد #id_code صفحه؛ اگر صفحه فیلد کد ندارد (مثل ویرایش فرمول ساخت)
        // از data-product-code روی #bom-table می‌خواند.
        buildBarcode: function (x, y) {
            var fmt = function (v) {
                var n = parseFloat(v);
                if (isNaN(n)) return '';
                return String(Math.round(n * 10) / 10);
            };
            var xs = fmt(x), ys = fmt(y);
            if (!xs || !ys) return '';
            var code = ($('#id_code').length ? ($('#id_code').val() || '') : ($('#bom-table').data('product-code') || '')).trim();
            return code ? code + '.' + xs + 'x' + ys : xs + 'x' + ys;
        },

        // فقط وقتی فیلد خالی است یا خودکار تولید شده، بارکد کامل به‌روز می‌شود؛
        // بارکد اندازه‌دار فقط بخش اندازهٔ انتهایش عوض می‌شود — مثل update_barcode_size سمت سرور
        syncBarcode: function () {
            var $f3 = $('#part-f3');
            if (!$f3.length) return;
            var auto = this.buildBarcode($('#part-length').val(), $('#part-width').val());
            if (!auto) return;
            var cur = ($f3.val() || '').trim();
            if (!cur || cur === this.lastAutoBarcode) {
                $f3.val(auto);
                this.lastAutoBarcode = auto;
                return;
            }
            var sizeRe = /^\d+(?:\.\d+)?x\d+(?:\.\d+)?$/;
            var segs = cur.split('.');
            if (sizeRe.test(segs[segs.length - 1])) {
                segs[segs.length - 1] = auto.split('.').pop();
                $f3.val(segs.join('.'));
                this.lastAutoBarcode = $f3.val();
            }
            // مقدار دستی بدون بخش اندازه دست‌نخورده می‌ماند
        },

        init: function () {
            this.bindEvents();
            this.initRuleDropdowns();
            this.loadPartModalFields();
        },

        bindEvents: function () {
            var self = this;

            // ---------- افزودن ردیف جدید BOM ----------
            $('#add-bom-row').off('click').on('click', function () {
                self.addRow();
            });

            // ---------- باز کردن مودال برای ایجاد ----------
            $(document).off('click', '.add-part-btn').on('click', '.add-part-btn', function () {
                self.currentRow = $(this).closest('.bom-row');
                self.resetModalToCreate();
                self.fillHiddenFields();
                $('#partModal').modal('show');
            });

            // ---------- باز کردن مودال برای ویرایش ----------
            $(document).off('click', '.edit-part-btn').on('click', '.edit-part-btn', function () {
                self.currentRow = $(this).closest('.bom-row');
                var partId = self.currentRow.attr('data-part-id');
                if (!partId) return;

                var url = self.getPartUrl(partId);
                $.getJSON(url, function (data) {
                    $('#partModalTitle').text('ویرایش قطعه');
                    $('#part-submit-btn').text('ذخیره تغییرات');
                    self.editMode = true;
                    self.editPartId = partId;

                    $('#part-name').val(data.name);
                    $('#part-material').val(data.material);
                    $('#part-length').val(data.length);
                    $('#part-width').val(data.width);
                    $('#part-turn').prop('checked', data.turn);
                    $('#part-f26').val(data.f26);
                    $('#part-f18').val(data.f18);
                    $('#part-f4').val(data.f4);
                    $('#part-f5').val(data.f5);
                    $('#part-f3').val(data.f3);
                    $('#part-routing').val(data.routing_code);
                    $('#part-base').val(data.base_part);
                    $('#part-grain').val(data.grain);
                    $('#part-pname').val(data.pname);

                    // بارکد خودکار: اگر خالی است یا با ابعاد فعلی می‌خواند، با تغییر ابعاد به‌روز می‌شود
                    var auto = self.buildBarcode(data.length, data.width);
                    self.lastAutoBarcode = (!data.f3 || data.f3 === auto) ? (auto || null) : null;
                    if (!data.f3 && auto) {
                        $('#part-f3').val(auto);
                    }

                    $('#partModal').modal('show');
                });
            });

            // ---------- بستن مودال ----------
            $('#partModal').off('hidden.bs.modal').on('hidden.bs.modal', function () {
                self.currentRow = null;
                self.resetModalToCreate();
            });

            // ---------- ارسال فرم مودال ----------
            $('#part-form').off('submit').on('submit', function (e) {
                e.preventDefault();
                self.submitPartForm();
            });

            // ---------- تولید خودکار بارکد ----------
            $('#part-length, #part-width').off('input change').on('input change', function () {
                self.syncBarcode();
            });
            $('#id_code').off('input').on('input', function () {
                self.syncBarcode();
            });
        },

        initRuleDropdowns: function () {
            var self = this;
            $('#bom-rows tr.bom-row').each(function () {
                self.applyRuleDropdown(this);
            });
        },

        resetModalToCreate: function () {
            $('#partModalTitle').text('ایجاد قطعه جدید');
            $('#part-submit-btn').text('ایجاد قطعه');
            $('#part-form')[0].reset();
            this.editMode = false;
            this.editPartId = null;
            this.lastAutoBarcode = null;
        },

        fillHiddenFields: function () {
            var categoryName = $('#id_category option:selected').text().trim();
            var productName = $('#id_name').val().trim();
            $('#part-grain').val(categoryName);
            $('#part-pname').val(productName);
        },

        // خطای فرم مودال را فارسی و کوتاه نشان می‌دهد؛ فیلدهای خطادار علامت می‌خورند
        showPartErrors: function (errors, message) {
            var $form = $('#part-form');
            $form.find('.is-invalid').removeClass('is-invalid');
            $form.find('.part-error-box').remove();
            var labels = {
                name: 'نام قطعه', material: 'متریال', length: 'طول', width: 'عرض',
                routing_code: 'مسیر تولید', f3: 'بارکد', f26: 'F26', f18: 'F18',
                f4: 'F4', f5: 'F5', base_part: 'قطعه پایه', pname: 'نام محصول', grain: 'دسته',
            };
            var fields = [];
            $.each(errors || {}, function (k) { fields.push(labels[k] || k); });
            var text = message || (fields.length ? 'ثبت نشد — کامل کنید: ' + fields.join('، ') : 'ثبت نشد.');
            $('<div class="alert alert-danger py-2 mb-3 part-error-box">').text(text).prependTo($form);
            $.each(errors || {}, function (k) {
                $form.find('[name="' + k + '"]').addClass('is-invalid');
            });
        },

        clearPartErrors: function () {
            $('#part-form').find('.is-invalid').removeClass('is-invalid');
            $('#part-form').find('.part-error-box').remove();
        },

        submitPartForm: function () {
            var self = this;
            if (!this.currentRow) {
                alert('ردیف انتخاب نشده است.');
                return;
            }
            // تعداد خالی = ۱
            var $qty = this.currentRow.find('input[name$="-quantity"]');
            if ($qty.length && !String($qty.val() || '').trim()) {
                $qty.val(1);
            }
            // اگر بارکد خالی مانده، پیش از ارسال خودکار بساز
            this.syncBarcode();
            this.clearPartErrors();

            var url = this.editMode
                ? this.editPartUrl(this.editPartId)
                : $('#bom-table').data('url-create-part');

            $.ajax({
                url: url,
                type: 'POST',
                data: $('#part-form').serialize(),
                success: function (response) {
                    if (response.success) {
                        self.currentRow.find('input[name$="-part"]').val(response.id);
                        self.currentRow.find('.part-name').text(response.name);
                        self.currentRow.attr('data-part-id', response.id);
                        // نمایش بارکد زیر نام قطعه در ردیف
                        var $cell = self.currentRow.find('.part-cell');
                        var $bc = $cell.find('.part-barcode');
                        if (!$bc.length) {
                            $bc = $('<span class="part-barcode text-muted small"></span>');
                            $cell.append($bc);
                        }
                        $bc.text(response.f3 || '').toggle(!!response.f3);
                        self.currentRow.find('.add-part-btn').remove();
                        if (!self.currentRow.find('.edit-part-btn').length) {
                            var editBtn = '<button type="button" class="btn btn-sm btn-outline-warning edit-part-btn" title="ویرایش قطعه"><i class="bi bi-pencil"></i></button>';
                            self.currentRow.find('.part-cell').append(editBtn);
                        }
                        $('#partModal').modal('hide');
                    } else {
                        self.showPartErrors(response.errors);
                    }
                },
                error: function () {
                    self.showPartErrors(null, 'ارتباط برقرار نشد.');
                }
            });
        },

        getPartUrl: function (partId) {
            return $('#bom-table').data('url-get-part') || '/ajax/get-part/'.replace(/\/$/, '') + '/' + partId + '/';
        },

        editPartUrl: function (partId) {
            return '/ajax/edit-part/' + partId + '/';
        },

        applyRuleDropdown: function (row) {
            var $row = $(row);
            var ruleHidden = $row.find('.size-rule-hidden');
            var presetSelect = $row.find('.size-rule-preset');
            var customInput = $row.find('.size-rule-custom');

            function syncRuleField() {
                var presetVal = presetSelect.val();
                if (!presetVal) {
                    presetSelect.show();
                    customInput.hide();
                    ruleHidden.val('');
                    return;
                }
                if (presetVal === 'custom') {
                    presetSelect.hide();
                    customInput.show();
                    ruleHidden.val(customInput.val());
                } else {
                    presetSelect.show();
                    customInput.hide();
                    ruleHidden.val(presetVal);
                }
            }

            presetSelect.off('change').on('change', syncRuleField);
            customInput.off('input').on('input', function () {
                if (presetSelect.val() === 'custom') {
                    ruleHidden.val(customInput.val());
                }
            });

            if (ruleHidden.val() && presetSelect.length) {
                var options = Array.from(presetSelect[0].options);
                var matched = options.find(function (opt) { return opt.value === ruleHidden.val(); });
                if (matched) {
                    presetSelect.val(ruleHidden.val());
                } else {
                    presetSelect.val('custom');
                    customInput.val(ruleHidden.val());
                }
            }
            syncRuleField();
        },

        buildEmptyRowHtml: function (index) {
            return '' +
                '<tr class="bom-row" data-part-id="">' +
                    '<td class="part-cell">' +
                        '<span class="part-name">قطعه‌ای انتخاب نشده</span>' +
                        '<button type="button" class="btn btn-sm btn-outline-success add-part-btn" title="ایجاد قطعه جدید">' +
                            '<i class="bi bi-plus"></i>' +
                        '</button>' +
                        '<input type="hidden" name="bom-' + index + '-part" id="id_bom-' + index + '-part">' +
                    '</td>' +
                    '<td><input type="number" name="bom-' + index + '-quantity" value="1" min="1" class="form-control" id="id_bom-' + index + '-quantity"></td>' +
                    '<td><select name="bom-' + index + '-color_part" class="form-select color-part-select" id="id_bom-' + index + '-color_part">' +
                        '<option value="" selected="">---------</option>' +
                        '<option value="بدنه">بدنه</option>' +
                        '<option value="در">در</option>' +
                        '<option value="دستگیره">دستگیره</option>' +
                        '<option value="پایه">پایه</option>' +
                        '<option value="صفحه">صفحه</option>' +
                    '</select></td>' +
                    '<td class="size-rule-cell">' +
                        '<input type="hidden" name="bom-' + index + '-size_adjustment_rule" class="size-rule-hidden" id="id_bom-' + index + '-size_adjustment_rule">' +
                        '<select class="form-select form-select-sm size-rule-preset">' +
                            '<option value="">--- انتخاب قانون ---</option>' +
                            '<option value="length + length_diff">طول + تغییر طول</option>' +
                            '<option value="length + length_diff/3">(طول + تغییر طول) ÷ ۳</option>' +
                            '<option value="length + length_diff/4">(طول + تغییر طول) ÷ ۴</option>' +
                            '<option value="length + width_diff">طول + تغییر عرض</option>' +
                            '<option value="length + height_diff">طول + تغییر ارتفاع</option>' +
                            '<option value="width + width_diff">عرض + تغییر عرض</option>' +
                            '<option value="height + height_diff">ارتفاع + تغییر ارتفاع</option>' +
                            '<option value="length + length_diff ; width + width_diff">طول + تغییر طول و عرض + تغییر عرض</option>' +
                            '<option value="custom">✏️ سفارشی</option>' +
                        '</select>' +
                        '<input type="text" class="form-control form-control-sm size-rule-custom" style="display:none;">' +
                    '</td>' +
                    '<td class="text-center"></td>' +
                    '<input type="hidden" name="bom-' + index + '-color_material_map" id="id_bom-' + index + '-color_material_map">' +
                '</tr>';
        },

        addRow: function () {
            var self = this;
            var totalForms = $('#id_bom-TOTAL_FORMS');
            var currentCount = parseInt(totalForms.val());
            var tbody = $('#bom-rows');
            var lastRow = tbody.find('tr.bom-row:last');

            var newRow;

            if (lastRow.length === 0) {
                newRow = $(this.buildEmptyRowHtml(currentCount));
                tbody.append(newRow);
                totalForms.val(currentCount + 1);
                this.applyRuleDropdown(newRow[0]);
                return;
            }

            newRow = lastRow.clone(true);

            newRow.find('input,select,textarea').each(function () {
                var name = $(this).attr('name');
                if (name) {
                    $(this).attr('name', name.replace('bom-' + (currentCount - 1) + '-', 'bom-' + currentCount + '-'));
                }
                var id = $(this).attr('id');
                if (id) {
                    $(this).attr('id', id.replace('bom-' + (currentCount - 1) + '-', 'bom-' + currentCount + '-'));
                }
                if ($(this).is('input[type="checkbox"]')) {
                    $(this).prop('checked', false);
                } else if ($(this).is('select')) {
                    $(this).val('');
                } else if (!$(this).is('[type="hidden"]')) {
                    $(this).val('');
                }
            });

            newRow.find('input[name$="-part"]').val('');
            newRow.find('input[name$="-id"]').val('');
            newRow.find('.part-name').text('قطعه‌ای انتخاب نشده');
            newRow.attr('data-part-id', '');
            newRow.find('.part-barcode').remove();
            newRow.find('.edit-part-btn, .add-part-btn').remove();
            var addBtn = '<button type="button" class="btn btn-sm btn-outline-success add-part-btn" title="ایجاد قطعه جدید"><i class="bi bi-plus"></i></button>';
            newRow.find('.part-cell').append(addBtn);
            newRow.find('td:last').html('');
            newRow.find('.size-rule-preset').val('');
            newRow.find('.size-rule-custom').hide().val('');
            newRow.find('.size-rule-hidden').val('');
            newRow.find('input[name$="-color_material_map"]').val('');
            // تعداد خالی = ۱
            newRow.find('input[name$="-quantity"]').val(1);

            tbody.append(newRow);
            totalForms.val(currentCount + 1);

            this.applyRuleDropdown(newRow[0]);
        },

        loadPartModalFields: function () {
            /* Cache selectors that the modal interacts with, ensuring they exist. */
            this.$table = $('#bom-table');
            this.$modal = $('#partModal');
        },

        // State
        currentRow: null,
        editMode: false,
        editPartId: null,
    };

    // ── Initialize on DOM ready ──
    $(document).ready(function () {
        if ($('#bom-table').length) {
            BomEditor.init();
        }
    });

})(jQuery);
