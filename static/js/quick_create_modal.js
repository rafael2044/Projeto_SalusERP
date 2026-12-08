/**
 * Helper genérico para Modais de Cadastro Rápido (Bulma CSS).
 *
 * Uso:
 * 1. Botão/link gatilho:
 *    <button type="button" data-quick-modal="qm-category" data-target-select="id_category">
 *      + Nova categoria
 *    </button>
 *
 * 2. Modal (fora do <form> principal):
 *    <div class="modal js-quick-create-modal" id="qm-category" data-quick-create-url="/url/">
 *      ...
 *      <div class="notification is-danger is-light is-size-7 is-hidden js-qm-error"></div>
 *      <input data-qm-field="name" ...>
 *      <button type="button" class="button is-link js-qm-save">Salvar</button>
 *      <button type="button" class="button is-light js-qm-close">Cancelar</button>
 *    </div>
 *
 * Ao salvar com sucesso, dispara o CustomEvent 'quick-create:success' (bubbles: true)
 * com detail = { data, select, modal }, e em seguida dispara 'change' no <select> alvo.
 */
(function () {
    'use strict';

    function getCsrfToken() {
        const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input && input.value) return input.value;
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function resetModalFields(modal) {
        modal.querySelectorAll('[data-qm-field]').forEach((el) => {
            if (el.type === 'checkbox') {
                el.checked = el.dataset.qmDefault === 'true';
            } else if (el.tagName === 'SELECT') {
                el.value = el.dataset.qmDefault !== undefined ? el.dataset.qmDefault : (el.options[0] ? el.options[0].value : '');
            } else {
                el.value = el.dataset.qmDefault || '';
            }
        });
        const errorBox = modal.querySelector('.js-qm-error');
        if (errorBox) {
            errorBox.textContent = '';
            errorBox.classList.add('is-hidden');
        }
    }

    function showError(modal, message) {
        const errorBox = modal.querySelector('.js-qm-error');
        if (!errorBox) return;
        errorBox.textContent = message || 'Não foi possível concluir o cadastro.';
        errorBox.classList.remove('is-hidden');
    }

    function openModal(modal, targetSelectId) {
        resetModalFields(modal);
        if (targetSelectId) {
            modal.dataset.targetSelect = targetSelectId;
        }
        modal.classList.add('is-active');
        const firstField = modal.querySelector('[data-qm-field]:not([type="checkbox"])');
        if (firstField) {
            setTimeout(() => firstField.focus(), 40);
        }
    }

    function closeModal(modal) {
        modal.classList.remove('is-active');
    }

    async function submitModal(modal) {
        const url = modal.dataset.quickCreateUrl;
        if (!url) return;

        const saveBtn = modal.querySelector('.js-qm-save');
        const errorBox = modal.querySelector('.js-qm-error');
        if (errorBox) {
            errorBox.textContent = '';
            errorBox.classList.add('is-hidden');
        }

        const params = new URLSearchParams();
        let missingRequired = false;
        modal.querySelectorAll('[data-qm-field]').forEach((el) => {
            const name = el.dataset.qmField;
            if (el.type === 'checkbox') {
                params.append(name, el.checked ? '1' : '');
            } else {
                const val = (el.value || '').trim();
                if (el.hasAttribute('required') && !val) {
                    missingRequired = true;
                }
                params.append(name, val);
            }
        });

        if (missingRequired) {
            showError(modal, 'Preencha os campos obrigatórios.');
            return;
        }

        if (saveBtn) {
            saveBtn.classList.add('is-loading');
            saveBtn.disabled = true;
        }

        try {
            const resp = await fetch(url, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                    'X-CSRFToken': getCsrfToken(),
                    'X-Requested-With': 'XMLHttpRequest',
                },
                body: params.toString(),
            });

            let data = {};
            try {
                data = await resp.json();
            } catch (_) {
                data = {};
            }

            if (!resp.ok) {
                showError(modal, data.error || 'Erro ao salvar cadastro.');
                return;
            }

            const selectId = modal.dataset.targetSelect;
            const select = selectId ? document.getElementById(selectId) : null;
            if (select && data.id !== undefined) {
                const strId = String(data.id);
                let opt = Array.from(select.options).find((o) => o.value === strId);
                if (!opt) {
                    opt = document.createElement('option');
                    opt.value = strId;
                    opt.textContent = data.label || strId;
                    select.appendChild(opt);
                } else if (data.label) {
                    opt.textContent = data.label;
                }
                select.value = strId;
            }

            modal.dispatchEvent(
                new CustomEvent('quick-create:success', {
                    bubbles: true,
                    detail: { data, select, modal },
                })
            );

            if (select) {
                select.dispatchEvent(new Event('change', { bubbles: true }));
            }

            closeModal(modal);
        } catch (err) {
            showError(modal, 'Erro de comunicação com o servidor. Tente novamente.');
        } finally {
            if (saveBtn) {
                saveBtn.classList.remove('is-loading');
                saveBtn.disabled = false;
            }
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('[data-quick-modal]').forEach((trigger) => {
            trigger.addEventListener('click', (e) => {
                e.preventDefault();
                const modal = document.getElementById(trigger.dataset.quickModal);
                if (modal) {
                    openModal(modal, trigger.dataset.targetSelect);
                }
            });
        });

        document.querySelectorAll('.js-quick-create-modal').forEach((modal) => {
            modal.querySelectorAll('.js-qm-close, .modal-background').forEach((btn) => {
                btn.addEventListener('click', () => closeModal(modal));
            });

            const saveBtn = modal.querySelector('.js-qm-save');
            if (saveBtn) {
                saveBtn.addEventListener('click', () => submitModal(modal));
            }

            modal.querySelectorAll('input[data-qm-field]').forEach((input) => {
                input.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        submitModal(modal);
                    }
                });
            });
        });

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                document.querySelectorAll('.js-quick-create-modal.is-active').forEach(closeModal);
            }
        });
    });
})();
