# Bibliotecas de terceiros (copiadas, sem CDN)

Servidas pelo próprio painel para que a CSP aceite só `'self'` (ADR 0008). O Dependabot não acompanha estes arquivos: atualize à mão, conferindo o hash.

| Arquivo | Versão | Origem | Licença | SHA-256 |
| --- | --- | --- | --- | --- |
| `htmx.min.js` | htmx 2.0.4 | `https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js` | 0BSD | `e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447` |
| `chart.umd.js` | Chart.js 4.4.7 | `https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.js` | MIT | `2812cb8825fdc57469eb2f7bb055e9429244e599920511ee477e828499b632cb` |

Os hashes foram conferidos com os publicados em `https://data.jsdelivr.com/v1/packages/npm/<pacote>@<versão>`. O teste `tests/unit/dashboard/test_vendor.py` falha se um arquivo mudar sem a tabela acompanhar.

Para atualizar:

```bash
curl -sSfL -o htmx.min.js https://cdn.jsdelivr.net/npm/htmx.org@<versão>/dist/htmx.min.js
shasum -a 256 htmx.min.js
```
