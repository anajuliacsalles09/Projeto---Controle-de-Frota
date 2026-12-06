(function () {
    const inputs = document.querySelectorAll('input[data-city-suggestions-url]');
    const responseCache = new Map();

    inputs.forEach(function (input) {
        const form = input.closest('form');
        const token = form && form.querySelector('[name="' + input.name + '_localizacao"]');
        if (!token) return;

        const wrapper = input.closest('.standard-field, .form-group') || input.parentElement;
        const list = document.createElement('div');
        list.className = 'city-suggestions';
        list.setAttribute('role', 'listbox');
        list.hidden = true;
        input.insertAdjacentElement('afterend', list);
        input.setAttribute('aria-expanded', 'false');

        let debounceTimer;
        let requestController;
        let searchSequence = 0;

        function closeList() {
            list.replaceChildren();
            list.hidden = true;
            input.setAttribute('aria-expanded', 'false');
        }

        function selectSuggestion(suggestion) {
            input.value = suggestion.label;
            token.value = suggestion.token;
            closeList();
            input.dispatchEvent(new CustomEvent('cityselected', { bubbles: true, detail: suggestion }));
        }

        function showResults(data) {
            closeList();
            if (data.error) {
                const message = document.createElement('div');
                message.className = 'city-suggestions-message';
                message.textContent = data.error;
                list.appendChild(message);
            } else if (data.auto_select && data.suggestions.length === 1) {
                selectSuggestion(data.suggestions[0]);
                return;
            } else if (data.suggestions.length) {
                data.suggestions.forEach(function (suggestion) {
                    const option = document.createElement('button');
                    option.type = 'button';
                    option.className = 'city-suggestion-option';
                    option.setAttribute('role', 'option');
                    option.textContent = suggestion.label;
                    option.addEventListener('click', function () {
                        selectSuggestion(suggestion);
                    });
                    list.appendChild(option);
                });
            } else {
                const message = document.createElement('div');
                message.className = 'city-suggestions-message';
                message.textContent = 'Nenhuma cidade brasileira encontrada.';
                list.appendChild(message);
            }
            list.hidden = false;
            input.setAttribute('aria-expanded', 'true');
        }

        async function searchCities(query, sequence) {
            const cacheKey = query.trim().toLocaleLowerCase('pt-BR');
            if (responseCache.has(cacheKey)) {
                showResults(responseCache.get(cacheKey));
                return;
            }
            if (requestController) requestController.abort();
            requestController = new AbortController();
            try {
                const url = new URL(input.dataset.citySuggestionsUrl, window.location.origin);
                url.searchParams.set('q', query.trim());
                const response = await fetch(url, {
                    credentials: 'same-origin',
                    headers: { Accept: 'application/json' },
                    signal: requestController.signal
                });
                const data = await response.json();
                if (sequence !== searchSequence) return;
                if (!response.ok && !data.error) {
                    data.error = 'Não foi possível buscar cidades agora.';
                }
                if (response.ok && !data.error) {
                    if (responseCache.size >= 50) responseCache.delete(responseCache.keys().next().value);
                    responseCache.set(cacheKey, data);
                }
                showResults(data);
            } catch (error) {
                if (error.name !== 'AbortError' && sequence === searchSequence) {
                    showResults({ error: 'Serviço de busca indisponível. Tente novamente.' });
                }
            }
        }

        function scheduleSearch() {
            const sequence = ++searchSequence;
            window.clearTimeout(debounceTimer);
            if (requestController) requestController.abort();
            const query = input.value.trim();
            if (query.length < 3) {
                closeList();
                return;
            }
            debounceTimer = window.setTimeout(function () {
                searchCities(query, sequence);
            }, 350);
        }

        input.addEventListener('input', function () {
            token.value = '';
            scheduleSearch();
        });
        input.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') closeList();
        });
        input.addEventListener('focus', function () {
            if (!token.value) scheduleSearch();
        });
        document.addEventListener('click', function (event) {
            if (!wrapper.contains(event.target)) closeList();
        });

        if (input.value.trim().length >= 3 && !token.value) scheduleSearch();
    });
}());
