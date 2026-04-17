# 🔍 Job Scraper

Automated job search aggregator for **Data Science & AI Engineer** roles. Searches multiple job boards via Google and compiles a structured daily digest.

![Python](https://img.shields.io/badge/Python-3.9+-blue?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## ✨ Features

- 🔎 Searches across **13+ job boards** (LinkedIn, Naukri, Indeed, Wellfound, and more)
- 🎯 Configurable search terms, locations, and experience levels
- 📊 Outputs structured JSON + readable markdown digest
- ⚙️ YAML-based configuration — easy to customize
- 🇮🇳 Optimized for Indian + Remote job markets

---

## 🚀 Quick Start

```bash
# Clone the repo
git clone https://github.com/Praneeth2226/job-scraper.git
cd job-scraper

# Install dependencies
pip install requests beautifulsoup4 pyyaml

# Run the scraper
python scrape_jobs.py
```

---

## ⚙️ Configuration

Edit `config.yaml` to customize:

- **Search terms** — job titles and keywords
- **Locations** — target cities/regions
- **Job boards** — which sites to search
- **Filters** — experience level, remote/on-site

---

## 📂 Project Structure

```
job-scraper/
├── scrape_jobs.py    # Main scraper script
├── config.yaml       # Search configuration
└── README.md
```

## 📋 Output

- `jobs.json` — structured job listing data
- `digest.md` — human-readable daily summary

---

## 📝 License

MIT

## 👤 Author

**Gamidi Sai Praneeth** — [GitHub](https://github.com/Praneeth2226) | [LinkedIn](https://linkedin.com/in/praneeth-gamidi-965a19265)
