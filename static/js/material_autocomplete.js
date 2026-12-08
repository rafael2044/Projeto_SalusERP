/* Autocomplete server-side reutilizável para seleção de materiais (Bulma CSS) */
window.initMaterialAutocomplete = function initMaterialAutocomplete({
    row,
    searchUrl,
    getWarehouseId = null,
    selectedMap = {},
    onSelect = null,
}) {
    const hiddenInput = row.querySelector('input[type="hidden"][name$="-material"]');
    const searchInput = row.querySelector('.material-search-input');
    const clearBtn = row.querySelector('.material-clear-btn');
    const dropdown = row.querySelector('.material-dropdown');
    const menuContent = row.querySelector('.material-dropdown-content');

    if (!hiddenInput || !searchInput || !dropdown || !menuContent) return null;

    let debounceTimer = null;
    let currentItems = [];
    let activeIndex = -1;
    let selectedMaterial = null;

    function closeMenu() {
        dropdown.classList.remove('is-active');
        activeIndex = -1;
    }

    function openMenu() {
        dropdown.classList.add('is-active');
    }

    function setClearVisibility() {
        if (clearBtn) {
            clearBtn.classList.toggle('is-hidden', !hiddenInput.value);
        }
    }

    function selectMaterial(item) {
        selectedMaterial = item;
        hiddenInput.value = item ? String(item.id) : '';
        searchInput.value = item ? item.label : '';
        setClearVisibility();
        closeMenu();
        if (onSelect) onSelect(item, row);
    }

    function highlightItem(index) {
        const links = menuContent.querySelectorAll('.dropdown-item[data-idx]');
        links.forEach((el, i) => el.classList.toggle('is-active', i === index));
        activeIndex = index;
    }

    function renderResults(items, requiresWarehouse = false) {
        currentItems = items;
        activeIndex = -1;

        if (requiresWarehouse) {
            menuContent.innerHTML =
                '<div class="dropdown-item is-size-7 has-text-grey">Selecione o almoxarifado de origem primeiro.</div>';
            openMenu();
            return;
        }

        if (!items.length) {
            menuContent.innerHTML =
                '<div class="dropdown-item is-size-7 has-text-grey">Nenhum material encontrado.</div>';
            openMenu();
            return;
        }

        menuContent.innerHTML = items
            .map((item, idx) => {
                const metaParts = [item.category, item.unit];
                if (item.available_stock !== null && item.available_stock !== undefined) {
                    metaParts.push(`Saldo: ${item.available_stock} ${item.unit}`);
                }
                const skuBadge = item.sku
                    ? `<span class="tag is-light is-small mr-1">${escapeHtml(item.sku)}</span>`
                    : '';
                return `
                    <a class="dropdown-item material-option" data-idx="${idx}">
                        <div class="is-flex is-justify-content-space-between is-align-items-center">
                            <span class="has-text-weight-medium is-size-7">${skuBadge}${escapeHtml(item.name)}</span>
                        </div>
                        <p class="is-size-7 has-text-grey mt-1">${escapeHtml(metaParts.join(' · '))}</p>
                    </a>
                `;
            })
            .join('');

        menuContent.querySelectorAll('.material-option').forEach((el) => {
            el.addEventListener('mousedown', (e) => {
                e.preventDefault();
                selectMaterial(currentItems[Number(el.dataset.idx)]);
            });
        });

        openMenu();
    }

    async function fetchMaterials(query) {
        const warehouseId = getWarehouseId ? getWarehouseId() : '';
        if (getWarehouseId && !warehouseId) {
            renderResults([], true);
            return;
        }

        const params = new URLSearchParams();
        if (query) params.set('q', query);
        if (warehouseId) params.set('warehouse', warehouseId);

        try {
            const response = await fetch(`${searchUrl}?${params.toString()}`, {
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (!response.ok) return;
            const data = await response.json();
            renderResults(data.results || []);
        } catch (_err) {
            closeMenu();
        }
    }

    async function refreshForWarehouse() {
        if (!hiddenInput.value) {
            if (onSelect) onSelect(null, row);
            return;
        }
        const warehouseId = getWarehouseId ? getWarehouseId() : '';
        if (getWarehouseId && !warehouseId) {
            if (onSelect) onSelect(selectedMaterial ? { ...selectedMaterial, balances: [], available_stock: null } : null, row);
            return;
        }
        const params = new URLSearchParams({ id: hiddenInput.value });
        if (warehouseId) params.set('warehouse', warehouseId);
        try {
            const response = await fetch(`${searchUrl}?${params.toString()}`, {
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (!response.ok) return;
            const data = await response.json();
            const item = (data.results || [])[0] || null;
            selectedMaterial = item;
            if (onSelect) onSelect(item, row);
        } catch (_err) {
            // noop
        }
    }

    searchInput.addEventListener('focus', () => {
        if (!hiddenInput.value) {
            fetchMaterials(searchInput.value.trim());
        }
    });

    searchInput.addEventListener('input', () => {
        if (hiddenInput.value) {
            hiddenInput.value = '';
            selectedMaterial = null;
            setClearVisibility();
            if (onSelect) onSelect(null, row);
        }
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
            fetchMaterials(searchInput.value.trim());
        }, 200);
    });

    searchInput.addEventListener('keydown', (e) => {
        if (!dropdown.classList.contains('is-active')) return;
        if (e.key === 'ArrowDown') {
            e.preventDefault();
            if (currentItems.length) {
                highlightItem((activeIndex + 1) % currentItems.length);
            }
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            if (currentItems.length) {
                highlightItem((activeIndex - 1 + currentItems.length) % currentItems.length);
            }
        } else if (e.key === 'Enter' && activeIndex >= 0 && currentItems[activeIndex]) {
            e.preventDefault();
            selectMaterial(currentItems[activeIndex]);
        } else if (e.key === 'Escape') {
            closeMenu();
        }
    });

    searchInput.addEventListener('blur', () => {
        setTimeout(() => {
            closeMenu();
            if (!hiddenInput.value) {
                searchInput.value = '';
            }
        }, 150);
    });

    if (clearBtn) {
        clearBtn.addEventListener('click', () => {
            selectMaterial(null);
            searchInput.focus();
        });
    }

    // Restaura estado caso o form volte com erro de validação
    if (hiddenInput.value && selectedMap[hiddenInput.value]) {
        selectMaterial(selectedMap[hiddenInput.value]);
    } else {
        setClearVisibility();
        if (onSelect) onSelect(null, row);
    }

    return {
        refreshForWarehouse,
        getSelected: () => selectedMaterial,
    };
};

function escapeHtml(str) {
    return String(str)
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        .replaceAll("'", '&#39;');
}
