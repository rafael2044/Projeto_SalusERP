/**
 * Modal global de confirmação de envio para formulários críticos (Bulma CSS).
 *
 * Uso: adicione atributos data-confirm-* na tag <form>:
 *   <form method="post"
 *         data-confirm-title="Confirmar Entrada de Estoque"
 *         data-confirm-message="Deseja confirmar o lançamento desta entrada?"
 *         data-confirm-button="Sim, confirmar entrada"
 *         data-confirm-btn-class="is-success">
 */
(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', () => {
        const modal = document.getElementById('global-confirm-submit-modal');
        if (!modal) return;

        const titleEl = modal.querySelector('.js-csm-title');
        const messageEl = modal.querySelector('.js-csm-message');
        const confirmBtn = modal.querySelector('.js-csm-confirm');
        const closeEls = modal.querySelectorAll('.js-csm-close, .modal-background');

        let pendingForm = null;
        let pendingSubmitter = null;

        function closeModal() {
            modal.classList.remove('is-active');
            pendingForm = null;
            pendingSubmitter = null;
            if (confirmBtn) {
                confirmBtn.classList.remove('is-loading');
                confirmBtn.disabled = false;
            }
        }

        function openModal(form, submitter) {
            pendingForm = form;
            pendingSubmitter = submitter || null;

            const title = form.dataset.confirmTitle || 'Confirmar operação';
            const message = form.dataset.confirmMessage || 'Deseja realmente confirmar e finalizar esta operação?';
            const btnText = form.dataset.confirmButton || 'Confirmar';
            const btnClass = form.dataset.confirmBtnClass || 'is-link';

            if (titleEl) titleEl.textContent = title;
            if (messageEl) messageEl.textContent = message;
            if (confirmBtn) {
                confirmBtn.textContent = btnText;
                confirmBtn.className = `button ${btnClass} js-csm-confirm`;
                confirmBtn.disabled = false;
            }

            modal.classList.add('is-active');
            if (confirmBtn) {
                setTimeout(() => confirmBtn.focus(), 40);
            }
        }

        document.querySelectorAll('form[data-confirm-message], form[data-confirm-title]').forEach((form) => {
            form.addEventListener('submit', (e) => {
                if (form.dataset.confirmed === 'true') {
                    return;
                }
                e.preventDefault();
                openModal(form, e.submitter);
            });
        });

        if (confirmBtn) {
            confirmBtn.addEventListener('click', () => {
                if (!pendingForm) return;
                const formToSubmit = pendingForm;
                const submitter = pendingSubmitter;

                confirmBtn.classList.add('is-loading');
                confirmBtn.disabled = true;
                formToSubmit.dataset.confirmed = 'true';

                if (submitter && submitter.name) {
                    const hidden = document.createElement('input');
                    hidden.type = 'hidden';
                    hidden.name = submitter.name;
                    hidden.value = submitter.value || '';
                    formToSubmit.appendChild(hidden);
                }

                formToSubmit.submit();
            });
        }

        closeEls.forEach((el) => el.addEventListener('click', closeModal));

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && modal.classList.contains('is-active')) {
                closeModal();
            }
        });
    });
})();
