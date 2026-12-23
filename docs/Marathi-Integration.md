# Marathi Integration Plan

English goes live first. Marathi is added later as extra rows, with no new tables and no copied scheme facts.

## 1. What is added per scheme

| Table | English today | When Marathi is added |
| --- | --- | --- |
| `schemes` | 1 row | No change |
| `scheme_sources` | 1 row (`en`) | 1 more row (`mr`) if there is a separate Marathi source |
| `scheme_translations` | 1 row (`en`) | 1 more row (`mr`) with its own search text and embedding |

Eligibility rules, amounts, categories and government level stay in one place, in English. Both languages therefore always give the same eligibility result.

## 2. Matching Marathi rows to English schemes

The existing project folder already has raw Marathi CSVs (1,534 rows). They share a common ID with the English files, but the database does not store it.

| Dataset | English schemes | One clear Marathi match | No match | Several matches |
| --- | --- | --- | --- | --- |
| Maharashtra | 831 | 829 | 1 | 1 |
| Mahamandal | 181 | 179 | 0 | 2 |
| Zilla Parishad | 515 | 443 | 40 | 32 |
| **Total** | **1,527** | **1,451 (95%)** | **41** | **35** |

**How reliable is the link?**

- **Maharashtra:** strong. All 808 myScheme pairs point to the same scheme page.
- **Mahamandal:** strong. Website and publication date agree for all 179.
- **Zilla Parishad:** needs checking. District and website agree, but some pairs are different schemes. For example, common ID 1702 pairs an English housing scheme with a Marathi health scheme.

**Never match on the plain `id` column.** The same number refers to different schemes in the two languages.

## 3. Steps

```mermaid
flowchart TD
    A[Marathi text ready] --> B[Match by dataset + common ID]
    B --> C{One clear match?}
    C -- No --> D[Manual review]
    C -- Yes --> E{Zilla Parishad?}
    E -- Yes --> F[Check the pair]
    E -- No --> G[Add Marathi source and translation rows]
    F --> G
    D --> G
    G --> H[Check names, amounts and dates]
    H --> I[Generate embedding]
    I --> J[Test Marathi questions]
    J --> K[Turn on Marathi search]
```

## 4. What the loader now does

1. Finds the English scheme by dataset and common ID, and stops unless there is exactly one match.
2. Writes only the Marathi source and translation. Scheme facts and review status never change.
3. Refuses Zilla Parishad rows, and rows that share an ID, until a person confirms the pair in a mapping file passed with `--pairs`: `{"zilla_parishad_schemes_mar.csv:5": "zilla_parishad_schemes_eng.csv:12"}`.
4. Refuses a pair if the myScheme pages differ.

In a trial with the raw Marathi files, 1,008 rows matched automatically (829 Maharashtra, 179 Mahamandal) and no duplicate schemes were created. The trial was undone; no Marathi data is loaded.

**Still to do on the real server:** check that Marathi words are split correctly by PostgreSQL keyword search, especially vowel signs.

## 5. How the bot behaves

| Situation | Behaviour |
| --- | --- |
| Marathi question, no Marathi data yet | Search the English data and answer in Marathi, noting that official details are in English |
| Marathi data available | Use the Marathi row |
| Marathi row missing for one scheme | Fall back to English for that scheme |
| Both language rows match a search | Count them as one scheme |

Scheme names, amounts and links must come from the database, not from the model's own translation.

## 6. Open points

- **Source of the Marathi text:** the raw Marathi CSVs or a fresh translation of the cleaned English text. Recommendation: use the raw Marathi files where the match is confirmed, because they hold the published wording, and translate only the gaps.
- **Documents and steps:** the structured lists are in English. Start with the Marathi text columns. If users need full Marathi lists, add one optional column to `scheme_translations` later; this affects nothing else.
