"""Publish the example notebooks in notebooks/ to Kaggle.

    pip install jupytext
    export KAGGLE_USERNAME=... KAGGLE_API_TOKEN=...
    python scripts/push_notebooks.py                 # push all, as private notebooks
    python scripts/push_notebooks.py defi --public   # push one, publicly
    python scripts/push_notebooks.py --dry-run       # only build the upload folders

Kaggle runs each notebook after the upload, so its outputs reflect the dataset on that day.
A public notebook can only use public datasets.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import jupytext
from slugify import slugify  # installed with the kaggle package

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from kaggle_pipeline import kaggle_sync  # noqa: E402

NOTEBOOKS = {
    "defi": {
        "source": "notebooks/defi_market_overview.py",
        "title": "DeFi Market Overview: TVL, Stablecoins, Yields",
        "datasets": ["defi-daily-tvl-stablecoins-dex-yields"],
        "tags": ["finance", "investing", "exploratory data analysis", "data visualization"],
    },
    "idr-fx": {
        "source": "notebooks/rupiah_since_1999.py",
        "title": "Rupiah since 1999: Crises, Trends and Volatility",
        "datasets": ["rupiah-idr-daily-exchange-rates"],
        "tags": ["currencies and foreign exchange", "economics", "time series analysis", "data visualization"],
    },
    "idn-air-quality": {
        "source": "notebooks/indonesia_air_quality.py",
        "title": "Indonesia Air Pollution: 31 Cities Compared",
        "datasets": ["indonesia-air-quality-hourly-pm25", "indonesia-daily-weather-31-cities"],
        "tags": ["pollution", "public health", "exploratory data analysis", "data visualization"],
    },
    "idn-weather": {
        "source": "notebooks/indonesia_weather.py",
        "title": "Indonesia Climate: Rain Seasons and Rising Heat",
        "datasets": ["indonesia-daily-weather-31-cities"],
        "tags": ["weather and climate", "exploratory data analysis", "data visualization"],
    },
    "imdb-sqlite": {
        "source": "notebooks/imdb_sqlite_example.py",
        "title": "IMDb in SQLite: Build and Query in Minutes",
        "datasets": ["imdb-sqlite-database"],
        "internet": True,  # downloads IMDb's files from datasets.imdbws.com
        "tags": ["movies and tv shows", "sql", "data cleaning", "beginner"],
    },
    "haze-forecast": {
        "source": "notebooks/haze_forecast_example.py",
        "title": "Tomorrow's Haze: PM2.5 Forecast for 31 Cities",
        "datasets": ["indonesia-air-quality-hourly-pm25", "indonesia-daily-weather-31-cities",
                     "indonesia-fire-hotspots-nasa-firms"],
        "models": ["indonesia-haze-pm25-next-day/scikitLearn/default/1"],
        "tags": ["pollution", "environment", "time series analysis", "regression"],
    },
    "idn-fires": {
        "source": "notebooks/indonesia_fires_and_haze.py",
        "title": "Indonesia's Fire Seasons from Space, and the Haze",
        "datasets": ["indonesia-fire-hotspots-nasa-firms", "indonesia-air-quality-hourly-pm25"],
        "tags": ["environment", "earth and nature", "pollution", "data visualization"],
    },
    "idn-quakes": {
        "source": "notebooks/indonesia_earthquakes.py",
        "title": "Indonesia's Earthquakes: Where, How Big, What Next",
        "datasets": ["indonesia-earthquakes-usgs-daily"],
        "tags": ["earth and nature", "geography", "exploratory data analysis", "data visualization"],
    },
    "aftershock-forecast": {
        "source": "notebooks/aftershock_forecast_example.py",
        "title": "After a Strong Quake: 7-Day Aftershock Forecast",
        "datasets": ["indonesia-earthquakes-usgs-daily"],
        "models": ["indonesia-aftershock-forecast/scikitLearn/default/2"],
        "tags": ["earth and nature", "time series analysis", "regression", "data visualization"],
    },
    "idn-wiki": {
        "source": "notebooks/what_indonesia_reads.py",
        "title": "What Indonesia Reads: 11 Years of Wikipedia",
        "datasets": ["indonesian-wikipedia-daily-top-articles"],
        "tags": ["popular culture", "culture and humanities", "exploratory data analysis", "data visualization"],
    },
    "attention-decay": {
        "source": "notebooks/attention_decay_example.py",
        "title": "How Long Does the Hype Last? Attention Forecast",
        "datasets": ["indonesian-wikipedia-daily-top-articles"],
        "models": ["wikipedia-attention-decay-forecast/scikitLearn/default/1"],
        "tags": ["popular culture", "time series analysis", "regression", "data visualization"],
    },
    "art-museums": {
        "source": "notebooks/art_museums.py",
        "title": "Who Gets Into the Museum? MoMA, Met, Cleveland",
        "datasets": ["art-museum-collections-moma-met-cleveland"],
        "tags": ["arts and entertainment", "culture and humanities", "exploratory data analysis", "data visualization"],
    },
    "supply-chain": {
        "source": "notebooks/supply_chain_monitor.py",
        "title": "Supply Chains from Space: Red Sea & Indonesia",
        "datasets": ["global-supply-chain-monitor-ports-chokepoints"],
        "tags": ["economics", "international relations", "time series analysis", "data visualization"],
    },
    "commodities": {
        "source": "notebooks/commodity_prices.py",
        "title": "Commodity Prices since 1960: Cycles & Indonesia",
        "datasets": ["world-commodity-prices-monthly-pink-sheet"],
        "tags": ["economics", "finance", "time series analysis", "data visualization"],
    },
    "electricity": {
        "source": "notebooks/electricity_transition.py",
        "title": "Who Still Runs on Coal? Power in 220 Countries",
        "datasets": ["global-electricity-mix-generation-emissions"],
        "tags": ["environment", "economics", "data visualization", "time series analysis"],
    },
    "idn-solar": {
        "source": "notebooks/indonesia_solar.py",
        "title": "Where Rooftop Solar Works Best in Indonesia",
        "datasets": ["indonesia-solar-irradiance-38-provinces-nasa"],
        "tags": ["weather and climate", "environment", "data visualization", "exploratory data analysis"],
    },
    "macro-asean": {
        "source": "notebooks/asean_macro.py",
        "title": "ASEAN at a Glance: Growth, Credit, Logistics",
        "datasets": ["asean-g20-macro-indicators-world-bank"],
        "tags": ["economics", "banking", "finance", "data visualization"],
    },
    "minerals": {
        "source": "notebooks/world_minerals.py",
        "title": "Indonesia on the Critical Minerals Map",
        "datasets": ["world-mineral-production-reserves-usgs"],
        "tags": ["economics", "earth and nature", "data visualization", "exploratory data analysis"],
    },
    "idn-retail": {
        "source": "notebooks/indonesia_minimarkets.py",
        "title": "Indomaret vs Alfamart: Who Leads Where?",
        "datasets": ["indonesia-minimarket-network-indomaret-alfamart"],
        "tags": ["retail and shopping", "business", "data visualization", "exploratory data analysis"],
    },
    "anime": {
        "source": "notebooks/anime_database.py",
        "title": "Fifty Years of Anime: What Gets Made and Loved",
        "datasets": ["anime-database-scores-studios-tags-franchises"],
        "tags": ["movies and tv shows", "popular culture", "data visualization", "exploratory data analysis"],
    },
    "airports": {
        "source": "notebooks/world_airports.py",
        "title": "Airports of the World and Indonesia's Airstrips",
        "datasets": ["world-airports-runways-ourairports"],
        "tags": ["geography", "data visualization", "exploratory data analysis", "business"],
    },
    "policy-rates": {
        "source": "notebooks/policy_rates.py",
        "title": "Who Follows the Fed? 70 Years of Policy Rates",
        "datasets": ["central-bank-policy-rates-daily-bis"],
        "tags": ["finance", "banking", "economics", "time series analysis"],
    },
    "olist-promise": {
        "source": "notebooks/olist_promise_cliff.py",
        "title": "The Promise Cliff: Delivery Dates vs Reviews",
        "datasets": ["olistbr/brazilian-ecommerce"],
        "tags": ["e-commerce services", "regression", "time series analysis", "data visualization"],
    },
    "dataco-audit": {
        "source": "notebooks/dataco_leakage_audit.py",
        "title": "98% Accuracy Is a Leak: Auditing DataCo",
        "datasets": ["shashwatwork/dataco-smart-supply-chain-for-big-data-analysis"],
        "tags": ["classification", "data cleaning", "exploratory data analysis", "data visualization"],
    },
    "hotel-overbooking": {
        "source": "notebooks/hotel_overbooking.py",
        "title": "Should This Hotel Overbook? A Booking Replay",
        "datasets": ["jessemostipak/hotel-booking-demand"],
        "tags": ["business", "classification", "simulations", "data visualization"],
    },
    "retail-inventory": {
        "source": "notebooks/retail_inventory_policy.py",
        "title": "From Invoices to Stock Levels: Inventory Policy",
        "datasets": ["mashlyn/online-retail-ii-uci"],
        "tags": ["business", "time series analysis", "simulations", "data visualization"],
    },
    "bank-calls": {
        "source": "notebooks/bank_call_budget.py",
        "title": "Who to Call on a Budget: Honest Bank Marketing",
        "datasets": ["henriqueyamahata/bank-marketing"],
        "tags": ["banking", "classification", "business", "data visualization"],
    },
    "superstore-discounts": {
        "source": "notebooks/superstore_discounts.py",
        "title": "Where Discounts Destroy Profit: Superstore Costs",
        "datasets": ["vivek468/superstore-dataset-final"],
        "tags": ["business", "retail and shopping", "exploratory data analysis", "data visualization"],
    },
    "fraud-queue": {
        "source": "notebooks/fraud_review_queue.py",
        "title": "Catching Money, Not Just Frauds: A Review Queue",
        "datasets": ["mlg-ulb/creditcardfraud"],
        "tags": ["banking", "classification", "business", "data visualization"],
    },
    "telco-retention": {
        "source": "notebooks/telco_retention_value.py",
        "title": "Who Is Worth Saving? Value-Based Churn Targeting",
        "datasets": ["blastchar/telco-customer-churn"],
        "tags": ["business", "classification", "survival analysis", "data visualization"],
    },
    "idn-politics": {
        "source": "notebooks/indonesia_politics_tracker.py",
        "title": "Indonesia's Political Pulse: Protests & Reshuffles",
        "datasets": ["indonesian-political-moves-database-2024-2026"],
        "tags": ["politics", "government", "time series analysis", "data visualization"],
    },
    "rogii-curves": {
        "source": "notebooks/rogii_curve_tracing.py",
        "title": "Tracing Well-Log Curves: U-Net + Row Tracker",
        "datasets": ["asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "kernels": ["well-log-curve-segmenter-longer-training", "well-log-curve-segmenter-more-wells",
                    "well-log-curves-ink-curve-identity-model"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "rogii-train": {
        "source": "notebooks/rogii_train_seg.py",
        "title": "Well-Log Curve Segmenter: Training (ROGII 2)",
        "datasets": ["asimandia/rogii-wellbore-train", "asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "rogii-train2": {
        "source": "notebooks/rogii_train_seg_continue.py",
        "title": "Well-Log Curve Segmenter: Longer Training",
        "datasets": ["asimandia/rogii-wellbore-train", "asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "kernels": ["well-log-curve-segmenter-training-rogii-2"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "rogii-train3": {
        "source": "notebooks/rogii_train_seg_more.py",
        "title": "Well-Log Curve Segmenter: More Wells",
        "datasets": ["asimandia/rogii-wellbore-train", "asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "kernels": ["well-log-curve-segmenter-training-rogii-2", "well-log-curve-segmenter-longer-training"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "rogii-icrops": {
        "source": "notebooks/rogii_instance_crops.py",
        "title": "Well-Log Curves: Crops with Per-Curve Labels",
        "datasets": ["asimandia/rogii-wellbore-train", "rogii-curvetrace"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
    },
    "rogii-train-emb": {
        "source": "notebooks/rogii_train_embed.py",
        "title": "Well-Log Curves: Ink + Curve Identity Model",
        "datasets": ["asimandia/rogii-wellbore-train", "asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "kernels": ["well-log-curves-crops-with-per-curve-labels", "well-log-curve-segmenter-more-wells"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "rogii-val-emb": {
        "source": "notebooks/rogii_validate_embed.py",
        "title": "Well-Log Curves: Identity Model Validation",
        "datasets": ["asimandia/rogii-wellbore-train", "asimandia/rogii-wellbore-test", "rogii-curvetrace"],
        "kernels": ["well-log-curves-ink-curve-identity-model"],
        "tags": ["computer vision", "image segmentation", "energy", "geology"],
        "gpu": True,
        "internet": True,
    },
    "movies": {
        "source": "notebooks/movies_oscars_and_recommender.py",
        "title": "Predicting Best Picture + a Movie Recommender",
        "datasets": ["movie-metadata-genre-crew-color-tech-specs"],
        "tags": ["movies and tv shows", "recommender systems", "popular culture", "data visualization"],
    },
}


def build_folder(name, owner, public, folder):
    cfg = NOTEBOOKS[name]
    nb = jupytext.read(ROOT / cfg["source"])
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    code_file = f"{slugify(cfg['title'])}.ipynb"
    jupytext.write(nb, folder / code_file)
    metadata = {
        "id": f"{owner}/{slugify(cfg['title'])}",
        "title": cfg["title"],
        "code_file": code_file,
        "language": "python",
        "kernel_type": "notebook",
        "is_private": not public,
        "enable_gpu": cfg.get("gpu", False),
        "enable_internet": cfg.get("internet", False),
        # "slug" is one of ours; "owner/slug" is someone else's dataset.
        "dataset_sources": [d if "/" in d else f"{owner}/{d}" for d in cfg["datasets"]],
        "model_sources": [f"{owner}/{m}" for m in cfg.get("models", [])],
        "kernel_sources": [k if "/" in k else f"{owner}/{k}" for k in cfg.get("kernels", [])],
        "keywords": cfg["tags"],
    }
    (folder / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2))
    return metadata


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", choices=[[]] + sorted(NOTEBOOKS), help="default: all notebooks")
    p.add_argument("--public", action="store_true", help="publish publicly (default: private)")
    p.add_argument("--dry-run", action="store_true", help="build the upload folders without pushing")
    args = p.parse_args()

    owner = os.environ.get("KAGGLE_USERNAME") or sys.exit("Set KAGGLE_USERNAME")
    api = None if args.dry_run else kaggle_sync.get_api()
    for name in args.names or sorted(NOTEBOOKS):
        with tempfile.TemporaryDirectory() as tmp:
            meta = build_folder(name, owner, args.public, Path(tmp))
            if args.dry_run:
                print(f"{name}: built {meta['id']} ({'public' if args.public else 'private'})")
                continue
            resp = api.kernels_push(tmp)
            error = getattr(resp, "error", None)
            if error:
                sys.exit(f"{name}: push failed: {error}")
            print(f"{name}: pushed {getattr(resp, 'url', meta['id'])} ({'public' if args.public else 'private'})")


if __name__ == "__main__":
    main()
