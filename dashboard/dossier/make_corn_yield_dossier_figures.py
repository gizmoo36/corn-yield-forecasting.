#!/usr/bin/env python3
"""Make the corn yield dossier figures after the final model finishes.

Only pandas, NumPy and Matplotlib are required. Place dossier_figure_inputs.zip
beside this script for the basemap and saved experiments. No model is refitted.
"""
import argparse
import gzip
import io
import json
import math
import re
from pathlib import Path
from datetime import datetime, timedelta
from zipfile import BadZipFile, ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.cm import ScalarMappable
from matplotlib.collections import PatchCollection
from matplotlib.colors import Normalize
from matplotlib.path import Path as MplPath
from matplotlib.patches import PathPatch
import numpy as np
import pandas as pd

YEARS = (2022, 2023, 2024, 2025)
RANK_DOYS = (161, 193, 225, 257, 273)
NAVY, ORANGE, TEAL, PURPLE = "#193c5c", "#c17722", "#147f76", "#8862a6"
INK, GRAY, GRID = "#1c3045", "#6c7f90", "#e5ebf1"
MASKS = {
    "PREVIOUS_CDL": ("Previous-year CDL", GRAY, "x", ":"),
    "CLEAN_REBUILT": ("Our ICDL", ORANGE, "o", "-"),
    "STUDY": ("Published ICDL", PURPLE, "D", "--"),
    "FINAL_CDL": ("Final CDL (hindsight)", TEAL, "^", "-."),
}
VARIANTS = {
    "TREND_ONLY": ("County trend alone", NAVY),
    "VEGETATION_ONLY": ("Raw vegetation only", "#829bb4"),
    "ANOMALIES_ONLY": ("Vegetation anomalies only", PURPLE),
    "VEG_HISTORY": ("Vegetation + trend", "#a84d5b"),
    "VEG_ANOM_HISTORY": ("Vegetation + anomalies + trend", ORANGE),
    "VEG_ANOM_HISTORY_YEAR": ("Add calendar year", TEAL),
    "VEG_ANOM_HISTORY_YEAR_WEATHER": ("Add PRISM weather", "#3d76a0"),
    "FULL": ("Full model", "#152d42"),
    "DIRECT_YIELD": ("Predict yield directly", NAVY),
    "RESIDUAL_PLUS_TREND": ("Predict departure, then add trend", ORANGE),
    "TOP_5": ("Top 5", ORANGE),
    "TOP_10": ("Top 10", PURPLE),
    "TOP_15": ("Top 15", TEAL),
}
RANK_NAMES = {
    "VEGETATION_ANOMALIES": "Raw vegetation + anomalies",
    "HISTORY_YEAR": "Trend + year", "HISTORY_SOIL": "Trend + year + soil",
    "HISTORY_SOIL_WEATHER": "Trend + year + soil + weather",
    "FULL_NO_ANOMALIES": "Full minus vegetation anomalies",
    "FULL_NO_SOIL": "Full minus all soil", "FULL_NO_WEATHER": "Full minus PRISM weather",
    "FULL_NO_VEGETATION": "Full minus raw vegetation", "FULL_NO_HISTORY": "Full minus yield history",
    "FULL_NO_YEAR": "Full minus calendar year", "FULL_NO_AWC": "Full minus AWC", "FULL_NO_CEC": "Full minus CEC",
    **{k: v[0] for k, v in VARIANTS.items() if k not in {"TOP_5", "TOP_10", "TOP_15", "VEG_HISTORY", "DIRECT_YIELD", "RESIDUAL_PLUS_TREND"}},
}
RANK_NAMES["VEG_ANOM_HISTORY_YEAR"] = "Vegetation + anomalies + trend + year"
RANK_NAMES["VEG_ANOM_HISTORY_YEAR_WEATHER"] = "Vegetation + anomalies + trend + year + weather"
GROUP_COLORS = {"history":"#617489", "year":"#a4789f", "soil":"#bb8a46",
                "weather":"#368797", "vegetation":"#4f8c61", "anomalies":"#7968a6"}

plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":10, "axes.spines.top":False,
                     "axes.spines.right":False, "axes.labelcolor":INK, "text.color":INK,
                     "xtick.color":GRAY, "ytick.color":GRAY, "savefig.facecolor":"white",
                     "pdf.fonttype":42})


def require_columns(data, columns):
    missing = set(columns) - set(data)
    if missing:
        raise ValueError("Missing CSV columns: " + ", ".join(sorted(missing)))
    return data


def table(source, **kwargs):
    return pd.read_csv(source, **kwargs)


def config_at(folder):
    path = folder/"run_config.json"
    if path.is_file() and (folder/"model_comparison_metrics.csv").is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def select_run(root, years):
    if not root.is_dir():
        raise FileNotFoundError(f"Model results folder does not exist: {root}")
    if (root/"run_config.json").is_file():
        choices = [(root, config_at(root))]
    else:
        choices = [(p, config_at(p)) for p in root.iterdir() if p.is_dir()]
    choices = [(p, cfg) for p, cfg in choices if set(years) <= set(cfg.get("test_years", []))]
    if not choices:
        raise ValueError(f"No completed run under {root} covers {year_label(years)}. Run the final model or pass --run with its output folder.")
    return max(choices, key=lambda item: ((item[0]/"run_config.json").stat().st_mtime_ns, item[0].name))


def year_label(years):
    years = sorted(set(years))
    if len(years) <= 1:
        return str(years[0]) if years else "No years"
    return f"{years[0]}–{years[-1]}" if years == list(range(years[0], years[-1]+1)) else ", ".join(map(str,years))


def title(fig, heading, note):
    fig.suptitle(heading, x=.065, y=.985, ha="left", fontsize=17, weight="bold")
    fig.text(.065,.935,note,ha="left",va="top",fontsize=9,color=GRAY)


def style(ax, xlab="", ylab=""):
    ax.set(xlabel=xlab,ylabel=ylab)
    ax.set_axisbelow(True)
    ax.grid(axis="y",color=GRID,lw=.8)
    for name in ("left","bottom"):
        ax.spines[name].set_color("#b0bfcc")
    ax.tick_params(length=0,pad=5)


def decorate_days(ax, days, counts=None):
    ax.set_xticks(days)
    if counts is not None:
        ax.set_xticklabels([f"{d}\nN={counts[d]:,}" if d in counts else str(d) for d in days], fontsize=8)
    ax.margins(x=.035)


def finish_figure(fig, rect=(.045,.075,.98,.90)):
    fig.tight_layout(rect=rect)


def common_variant_data(frame, years, variants, metrics=None):
    all_years = set(years)
    subset = frame.loc[frame.year.isin(years)&frame.variant.isin(variants)].copy()
    if set(subset.year) != all_years or set(subset.variant) != set(variants):
        raise ValueError("Selected years or variants are missing from the experiment table.")
    if subset.duplicated(["year","doy","variant"]).any():
        raise ValueError("Duplicate year/checkpoint/variant rows.")
    counts = subset.groupby(["year","doy"]).variant.nunique()
    days_by_year = subset.groupby("year").doy.apply(lambda d: tuple(sorted(d.unique())))
    if not counts.eq(len(variants)).all() or days_by_year.nunique()!=1:
        raise ValueError("Not all years and variants were scored at the same checkpoints.")
    if metrics is not None and not np.isfinite(subset[metrics]).all().all():
        raise ValueError("Some required scores are not finite.")
    if "n_test" in subset and not subset.groupby(["year","doy"]).n_test.nunique().eq(1).all():
        raise ValueError("Variants do not share county counts within each year and cutoff.")
    return subset


def experiment_tracks(data, years, variants, heading, subtitle, mask=None):
    subset = common_variant_data(data, years, variants, ["r2","rmse"])
    means = subset.groupby(["doy","variant"])[["r2","rmse"]].mean().reset_index()
    fig, axes = plt.subplots(1,2, figsize=(12,5.1))
    footer = "The same counties were used for all displayed variants at each year and cutoff."
    if len(years) > 1:
        footer += " Each holdout year has equal weight."
    for ax, metric, ylabel in zip(axes, ["r2","rmse"], ["Predictive R²", "RMSE (bu/acre)"]):
        for v in variants:
            label, color = VARIANTS[v]
            q=means.loc[means.variant.eq(v)].sort_values("doy")
            ax.plot(q.doy,q[metric],color=color,label=label, marker="o",ms=4,lw=1.75, ls="--" if v in {"FULL","DIRECT_YIELD","TREND_ONLY"} else "-")
        style(ax,"Forecast cutoff (DOY)",ylabel)
        days=sorted(means.doy.unique())
        decorate_days(ax,days,{int(r.doy):int(r.n_test) for r in subset.itertuples()} if len(years)==1 and "n_test" in subset else None)
    title(fig,heading,subtitle)
    fig.legend(*axes[0].get_legend_handles_labels(),loc="lower center",bbox_to_anchor=(.51,.048),ncol=min(4,len(variants)),frameon=False,fontsize=9)
    fig.text(.065,.025,footer,fontsize=8,color=GRAY)
    finish_figure(fig,(.05,.16,.98,.90))
    return fig


def per_year_tracks(data, years, variants, heading, subtitle):
    subset = common_variant_data(data,years,variants,["r2"])
    ncol = min(2,len(years))
    top_features = variants[0] == "TOP_5"
    width = max(8.6 if top_features else 6.1, 6.1*ncol)
    height = 3.25*math.ceil(len(years)/ncol)+(.95 if top_features else .8)
    fig, axes = plt.subplots(math.ceil(len(years)/ncol),ncol,figsize=(width,height),squeeze=False,sharey=True)
    for ax, y in zip(axes.flat,years):
        d=subset.loc[subset.year.eq(y)]
        for v in variants:
            label,color=VARIANTS[v]
            if variants[0]=="TREND_ONLY":
                color={"TREND_ONLY":NAVY,"VEGETATION_ONLY":ORANGE,"FULL":TEAL}.get(v,color)
            q=d[d.variant.eq(v)].sort_values("doy")
            dashed = v=="TREND_ONLY" or (top_features and v=="FULL")
            ax.plot(q.doy,q.r2,label=label,color=color,marker="o",ms=4,lw=1.7,ls="--" if dashed else "-")
        ax.set_title(str(y),loc="left",weight="bold")
        style(ax,"Forecast cutoff (DOY)", "Predictive R²")
        counts=d.groupby("doy").n_test.first().astype(int).to_dict()
        decorate_days(ax,sorted(counts),counts)
    for ax in list(axes.flat)[len(years):]: ax.set_visible(False)
    title(fig,heading,subtitle)
    fig.legend(*axes.flat[0].get_legend_handles_labels(),loc="lower center",bbox_to_anchor=(.52,.036),ncol=min(4,len(variants)),frameon=False,fontsize=9)
    finish_figure(fig,(.03,.14 if top_features else .11,.985,.90))
    return fig


def target_comparison(data,years,stamp):
    variants=["DIRECT_YIELD","RESIDUAL_PLUS_TREND"]
    d=common_variant_data(data,years,variants,["r2","rmse"])
    mean=d.groupby(["doy","variant"])[["r2","rmse"]].mean().unstack("variant")
    days=mean.index.tolist()
    fig,axes=plt.subplots(2,2,figsize=(11,6.5),sharex=True)
    for j,(metric,ylab,delta_label) in enumerate([("r2","Predictive R²","Change in R²"),
                                                  ("rmse","RMSE (bu/acre)","RMSE reduction (bu/acre)")]):
        for v in variants:
            label,color=VARIANTS[v]
            axes[0,j].plot(days,mean[metric][v],label=label,color=color,marker="o",ms=4,lw=1.65,
                           ls="--" if v=="DIRECT_YIELD" else "-")
        delta=mean[metric][variants[1]]-mean[metric][variants[0]]
        if metric=="rmse": delta=-delta
        axes[1,j].bar(days,delta,width=10,color=[ORANGE if x>=0 else NAVY for x in delta])
        axes[1,j].axhline(0,color=GRAY,lw=.7)
        style(axes[0,j],ylab=ylab)
        style(axes[1,j],"Forecast cutoff (DOY)",delta_label)
        decorate_days(axes[1,j],days)
    title(fig,"Should the model predict yield or departure from trend?",stamp)
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc="upper center",bbox_to_anchor=(.50,.89),ncol=2,frameon=False)
    fig.text(.065,.035,"Positive bars favor predicting the departure and adding the county trend back.",fontsize=8.5,color=GRAY)
    finish_figure(fig,(.04,.095,.98,.81))
    return fig


def historical_skill(data,years):
    q=data.loc[data.year.isin(years)&data.cohort.eq("all_eligible")].sort_values("year")
    if set(q.year)!=set(years): raise ValueError("Historical trend table lacks a requested year.")
    fig,(a,b)=plt.subplots(2,1,figsize=(9,5.7),sharex=True,gridspec_kw={"height_ratios":[2.3,1]})
    a.plot(q.year,q.r2,color=NAVY,marker="o",lw=2)
    bars=b.bar(q.year,q.n_counties,.42,color="#a7c0d3")
    b.bar_label(bars,labels=[str(n) for n in q.n_counties],padding=3,fontsize=8)
    b.set_ylim(0,1.22*q.n_counties.max())
    b.set_xticks(years)
    if len(years)==1: b.set_xlim(years[0]-.48,years[0]+.48)
    style(a,ylab="Predictive R²")
    style(b,"Holdout year","Eligible counties")
    title(fig,"County yield forecast skill from historical trends",f"{year_label(years)} | county trends fitted to earlier years only")
    fig.text(.065,.036,"Scoring requires a reported yield in the holdout year and at least three earlier observations.",fontsize=8.5,color=GRAY)
    finish_figure(fig,(.04,.09,.98,.90))
    return fig

def history_pair(data, years, short_window=False):
    d=data.loc[data.year.isin(years)].sort_values("year")
    if set(d.year)!=set(years):
        raise ValueError("Historical baseline table does not cover all selected years.")
    fig, axes = plt.subplots(2,1,figsize=(9,6.4),sharex=True)
    specs = (("trend_r2","trend_rmse_bu_per_acre","Five-year linear trend","mean_r2","mean_rmse_bu_per_acre","n_counties")
             if short_window else ("linear_matched_r2","linear_matched_rmse","Expanding linear trend","trailing_mean_r2","trailing_mean_rmse","n_ge3"))
    for ax, x, z, ylab in [(axes[0],specs[0],specs[3],"Predictive R²"),(axes[1],specs[1],specs[4],"RMSE (bu/acre)")]:
        ax.plot(d.year,d[x],color=NAVY,marker="o",lw=1.9,label=specs[2])
        ax.plot(d.year,d[z],color=ORANGE,marker="D",lw=1.9,label="Five-year mean")
        style(ax,ylab=ylab)
        ax.margins(x=.08)
    axes[0].legend(loc="best",frameon=False)
    axes[1].set_xticks(d.year,[f"{y}\nN={n:,}" for y,n in zip(d.year,d[specs[5]])])
    axes[1].set_xlabel("Holdout year")
    title(fig, "Does a five-year trend beat a five-year mean?" if short_window else "County yield history: expanding trend or five-year mean?",
          f"{year_label(years)} holdouts | USDA NASS yield reports only | matched counties within each year")
    msg=("Both baselines use the same reports from the prior five calendar years (at least three)."
         if short_window else "The trend uses all earlier reports. The mean uses the prior five calendar years (at least three reports).")
    fig.text(.065,.035,msg,fontsize=8.5,color=GRAY)
    finish_figure(fig,(.04,.10,.98,.90))
    return fig


def coverage(data, years):
    d=data.loc[data.year.isin(years)].sort_values("year")
    if set(d.year)!=set(years):
        raise ValueError("Yield coverage table does not cover all selected years.")
    fig,ax=plt.subplots(figsize=(9,4.85)); x=np.arange(len(d))
    for shift,name,color,label in [(-.24,"n_ge3",TEAL,"At least 3 of 5 years"),(0,"n_ge4","#58949a","At least 4 of 5 years"),(.24,"n_eq5","#a6b9c9","All 5 years")]:
        bars=ax.bar(x+shift,d[name],.22,color=color,label=label)
        ax.bar_label(bars,labels=[str(n) for n in d[name]],padding=3,fontsize=8)
    ax.set_xticks(x,d.year); ax.set_ylim(0,1.22*d.n_ge3.max())
    style(ax,"Holdout year","Eligible counties"); ax.legend(frameon=False,ncol=3,loc="upper left")
    title(fig,"County coverage under different yield history requirements",f"{year_label(years)} holdouts | USDA NASS county grain yield")
    fig.text(.065,.04,"Each county needs a reported yield in the holdout year. Prior reports are counted over the same five calendar years.",fontsize=8.5,color=GRAY)
    finish_figure(fig,(.045,.10,.98,.90))
    return fig


def mask_curves(data,year,stamp):
    d=data.loc[data.year.eq(year)]
    days=sorted(d.doy.unique())
    counts=d.groupby("doy").n_test.first().astype(int).to_dict()
    if not d.groupby("doy").n_test.nunique().eq(1).all():
        raise ValueError("Saved masks use different county counts at one or more cutoffs.")
    fig,axes=plt.subplots(1,2,figsize=(13,5.1))
    for ax,k,ylabel in zip(axes,("r2","rmse"),("Predictive R²","RMSE (bu/acre)")):
        for mask,(label,color,marker,ls) in MASKS.items():
            v=d.loc[d.testing_mask.eq(mask)].set_index("doy")[k].reindex(days)
            if v.notna().any():
                ax.plot(days,v,label=label,color=color,marker=marker,lw=1.8,ls=ls,ms=5)
        style(ax,"Forecast cutoff (DOY)",ylabel)
        decorate_days(ax,days,counts)
    title(fig,f"Forecast performance by crop mask | {year}",stamp+" | same counties across available masks at each cutoff")
    fig.legend(*axes[0].get_legend_handles_labels(),loc="lower center",bbox_to_anchor=(.51,.021),ncol=4,frameon=False,fontsize=9)
    finish_figure(fig,(.04,.12,.98,.90))
    return fig


def doy273(data,years,stamp):
    d=data.loc[data.doy.eq(273)]
    if set(d.year)!=set(years): raise ValueError("Final model run lacks DOY 273 for a selected year.")
    if not d.groupby("year").n_test.nunique().eq(1).all() or not d.groupby("year").trend_baseline_rmse.nunique().eq(1).all():
        raise ValueError("DOY 273 forecasts do not share a county-trend baseline within year.")
    baseline=d.groupby("year").first().reindex(years)
    fig,axes=plt.subplots(1,2,figsize=(10.5,4.65))
    for mask,(label,color,marker,ls) in MASKS.items():
        q=d.loc[d.testing_mask.eq(mask)].set_index("year").reindex(years)
        if not q.rmse.notna().any(): continue
        for ax,metric in zip(axes,("rmse","mse_skill_vs_trend")):
            ax.plot(years,q[metric]*(100 if metric=="mse_skill_vs_trend" else 1),label=label,color=color,marker=marker,ls=ls,lw=1.65)
    axes[0].plot(years,baseline.trend_baseline_rmse,label="County trend alone",color=INK,ls=":",marker="o")
    axes[1].axhline(0,color="#abb8c4",lw=.8)
    for ax,label in zip(axes,("RMSE (bu/acre)","Reduction in MSE (%)")):
        style(ax,"Holdout year",label)
        ax.set_xticks(years,[f"{y}\nN={int(baseline.loc[y,'n_test']):,}" for y in years])
        if len(years)==1: ax.set_xlim(years[0]-.38,years[0]+.38)
    title(fig,"Late-season forecast skill relative to the county trend","DOY 273 | "+stamp+" | county sets may change across years")
    fig.legend(*axes[0].get_legend_handles_labels(),loc="lower center",bbox_to_anchor=(.5,.025),ncol=3,frameon=False,fontsize=9)
    finish_figure(fig,(.04,.145,.985,.90))
    return fig


def bars_panel(ax, part, value, label, top):
    part = part.nlargest(top,value).sort_values(value)
    ax.barh(part.feature,part[value],color=part.group.map(GROUP_COLORS).fillna("#7c8c9a"))
    ax.set_title(label,loc="left",fontsize=10,weight="bold")
    ax.tick_params(axis="y",labelsize=8)
    style(ax)


def shap_figure(data, year, top, native):
    raw = data[data.year.eq(year)]
    panels=[]
    for doy in (65,241):
        cohort="native" if native and doy==241 else "matched"
        for mask in ("PREVIOUS_CDL","CLEAN_REBUILT","FINAL_CDL"):
            q=raw[raw.doy.eq(doy)&raw.testing_mask.eq(mask)&raw.cohort.eq(cohort)]
            if not q.empty: panels.append((doy,mask,cohort,q))
    if not panels: raise ValueError(f"No saved SHAP values for {year} and the requested cohorts.")
    fig,axes=plt.subplots(3,2,figsize=(11,9.1),squeeze=False)
    value="mean_abs_shap_bu_per_acre"
    maxval=max(q[value].max() for _,_,_,q in panels)
    for i,mask in enumerate(("PREVIOUS_CDL","CLEAN_REBUILT","FINAL_CDL")):
        for j,doy in enumerate((65,241)):
            ax=axes[i,j]
            match=[(cohort,q) for d,m,cohort,q in panels if (d,m)==(doy,mask)]
            if not match:
                ax.axis("off")
                ax.text(.5,.55,"Our ICDL unavailable at DOY 65" if (doy,mask)==(65,"CLEAN_REBUILT") else "No saved SHAP data",ha="center",transform=ax.transAxes,color=GRAY)
                continue
            cohort,q=match[0]
            bars_panel(ax,q,value,f"DOY {doy} | {MASKS[mask][0]} | N={int(q.n_counties.iloc[0]):,}",top)
            ax.set_xlim(0,maxval*1.08); ax.grid(axis="x",color=GRID)
            if i==2: ax.set_xlabel("Mean absolute SHAP (bu/acre)")
    title(fig,f"Feature importance by forecast mask | {year}","Saved SHAP experiment | "+("matched early; individual mask cohorts at DOY 241" if native else "counties matched across masks at each cutoff"))
    finish_figure(fig,(.04,.054,.98,.90))
    return fig


def gain_figure(data,year,stamp,top):
    d=data.loc[data.year.eq(year)&data.doy.isin([65,241])].copy()
    if d.empty: raise ValueError(f"No training gain at DOY 65 or 241 for {year}.")
    groupmap={"Historical yield trend":"history", "Calendar year":"year", "PRISM weather":"weather",
              "Soil AWC100":"soil","Soil CEC":"soil","Vegetation raw and seasonal":"vegetation","Vegetation anomalies":"anomalies"}
    d["group"]=d.group.map(groupmap);d["gain"]=100*d.gain_share
    days=sorted(d.doy.unique())
    fig, axes=plt.subplots(1,len(days),figsize=(6.2*len(days),4.8),squeeze=False)
    for doy,ax in zip(days,axes.flat):
        bars_panel(ax,d[d.doy.eq(doy)],"gain",f"DOY {doy}",top)
        ax.set(xlabel="Share of total training split gain (%)",xlim=(0,max(d.gain.max()*1.1,.01)))
        ax.grid(axis="x",color=GRID)
    title(fig,f"Training feature importance | {year}",stamp+" | one fit per cutoff shared across test masks (gain, not SHAP)")
    finish_figure(fig)
    return fig


def rank_figure(data,years):
    subset=common_variant_data(data[data.doy.isin(RANK_DOYS)],years,tuple(RANK_NAMES),["r2","rmse","mae"])
    if len(subset)!=len(years)*len(RANK_DOYS)*len(RANK_NAMES):
        raise ValueError("The ranking needs all 19 variants and all five comparison dates per selected year.")
    if not subset.groupby("year").n_test.nunique().eq(1).all():
        raise ValueError("Use paired_metrics.csv from the matched ranking experiment.")
    avg=subset.groupby("variant")[["r2","rmse","mae"]].mean().sort_values("rmse")
    colors=[NAVY if k=="FULL" else TEAL if k.startswith("FULL_NO_") else "#85a9c9" for k in avg.index]
    fig,axes=plt.subplots(1,3,figsize=(14,7.6),sharey=True)
    fig.subplots_adjust(left=.31,right=.975,top=.865,bottom=.12,wspace=.24)
    y=np.arange(len(avg))
    for ax,key,label in zip(axes,("rmse","r2","mae"),("RMSE (bu/acre)","Predictive R²","MAE (bu/acre)")):
        bars=ax.barh(y,avg[key],height=.68,color=colors)
        ax.bar_label(bars,fmt="%.3f" if key=="r2" else "%.2f",padding=3,fontsize=8)
        ax.margins(x=.18)
        style(ax,label);ax.grid(axis="x",color=GRID);ax.grid(axis="y",visible=False)
    axes[0].set_yticks(y,[RANK_NAMES[v] for v in avg.index],fontsize=9);axes[0].invert_yaxis()
    title(fig,"All feature sets compared on the same forecast dates",
          f"{year_label(years)} | saved paired feature-set experiment | DOY 161, 193, 225, 257, 273")
    return fig


def removals(data,years,metric):
    d=data[data.year.isin(years)&data.doy.isin(RANK_DOYS)]
    keys=[k for k in RANK_NAMES if k.startswith("FULL_NO_")]
    d=common_variant_data(d,years,(*keys,"FULL"),[metric])
    wide=d.pivot(index=["year","doy"],columns="variant",values=metric)
    if len(wide)!=len(years)*len(RANK_DOYS): raise ValueError("Missing comparison dates.")
    delta=wide[keys].subtract(wide["FULL"],axis=0)
    if metric=="r2": delta=-delta
    a=delta.groupby("doy").mean().T
    means=a.mean(axis=1).sort_values(ascending=False)
    a=a.loc[means.index]
    fig,(ax,bar)=plt.subplots(1,2,figsize=(12,5.25),gridspec_kw={"width_ratios":[2.5,1]})
    fig.subplots_adjust(left=.28,right=.965,top=.84,bottom=.17,wspace=.17)
    vmax=max(np.abs(a.to_numpy()).max(),.0001)
    ax.imshow(a,aspect="auto",cmap="RdYlGn_r",vmin=-vmax,vmax=vmax)
    ax.set_yticks(range(len(a)),[RANK_NAMES[v] for v in a.index],fontsize=8.5)
    ax.set_xticks(range(len(a.columns)),a.columns);ax.set_xlabel("Forecast cutoff (DOY)")
    for i,row in enumerate(a.to_numpy()):
        for j,val in enumerate(row): ax.text(j,i,f"{val:+.3f}" if metric=="r2" else f"{val:+.2f}",ha="center",va="center",fontsize=8)
    bar.barh(range(len(means)),means,color=["#af4545" if v>=0 else TEAL for v in means])
    bar.set_ylim(ax.get_ylim());bar.set_yticks([]);bar.axvline(0,color=GRAY,lw=.75)
    bar.set_xlabel("Mean change across year/cutoff pairs")
    title(fig,"How does removing a feature group affect accuracy?",f"{year_label(years)} | paired {'R² loss' if metric=='r2' else 'RMSE increase (bu/acre)'} relative to the full model")
    fig.text(.065,.027,"Positive values indicate that removing the feature group worsened forecasts.",fontsize=8.5,color=GRAY)
    return fig


def boundary_patch(rings):
    vertices=[];codes=[]
    for ring in rings:
        if len(ring)<4: raise ValueError("Invalid boundary polygon.")
        vertices.extend(ring)
        codes.extend([MplPath.MOVETO]+[MplPath.LINETO]*(len(ring)-2)+[MplPath.CLOSEPOLY])
    return PathPatch(MplPath(vertices,codes))


def decode_boundaries(payload, state_codes=None):
    d=json.loads(gzip.decompress(payload))
    if d["crs"]!="EPSG:5070": raise ValueError("Expected EPSG:5070 county boundaries.")
    patches=[]; ids=[]
    for fips,polygons in d["counties"]:
        if state_codes is not None and fips[:2] not in state_codes:
            continue
        patches.extend(boundary_patch(rings) for rings in polygons)
        ids.extend([fips]*len(polygons))
    # The packaged boundary builder emits state unions in first county occurrence order.
    order=list(dict.fromkeys(fips[:2] for fips,_ in d["counties"]))
    if len(order)!=len(d["states"]): raise ValueError("County/state boundary index mismatch.")
    states=[boundary_patch(r) for key,s in zip(order,d["states"])
            if state_codes is None or key in state_codes for r in s]
    xy=np.concatenate([p.get_path().vertices for p in states])
    lo,hi=xy.min(axis=0),xy.max(axis=0);pad=(hi-lo)*.02
    return patches,ids,states,(lo-pad,hi+pad),d["source"]


def map_figure(data,year,basemap,stamp,mask_grid=False):
    panels=[]
    for doy,masks in ((65,("PREVIOUS_CDL","FINAL_CDL")),(241,tuple(MASKS))):
        if not mask_grid and doy!=241: continue
        for mask in (masks if mask_grid else ("CLEAN_REBUILT",)):
            p=data.loc[data.year.eq(year)&data.doy.eq(doy)&data.testing_mask.eq(mask)]
            if not p.empty: panels.append((doy,mask,p.set_index("FIPS").predicted_yield))
    if not panels: raise ValueError("No suitable county predictions (requires Our ICDL at DOY 241 for the standalone map).")
    if mask_grid:
        common=set.intersection(*(set(s.index) for _,_,s in panels))
        if not common: raise ValueError("The selected map panels have no shared counties.")
        panels=[(d,m,s.loc[sorted(common)]) for d,m,s in panels]
    patches,ids,states,limits,source=basemap
    if any(not p.index.is_unique or not set(p.index)<=set(ids) for _,_,p in panels):
        raise ValueError("Duplicate county predictions or FIPS not represented in the basemap.")
    ncol=3 if mask_grid else 1;nrow=math.ceil(len(panels)/ncol)
    fig,axes=plt.subplots(nrow,ncol,figsize=(12.5,8.9) if mask_grid else (8.4,5.8),squeeze=False)
    fig.subplots_adjust(top=.86,bottom=.18,left=.035,right=.98,hspace=.25)
    cmap=plt.get_cmap("YlGn").with_extremes(bad="#dddddd");norm=Normalize(40,250)
    for ax,(day,mask,p) in zip(axes.flat,panels):
        ax.add_collection(PatchCollection(states,facecolors="#dddddd",edgecolors="none"))
        ax.add_collection(PatchCollection(patches,facecolors=cmap(norm(p.reindex(ids).to_numpy())),edgecolors="#b4b4b4",linewidths=.11))
        ax.add_collection(PatchCollection(states,facecolors="none",edgecolors="#575757",linewidths=.43))
        lo,hi=limits;ax.set(xlim=(lo[0],hi[0]),ylim=(lo[1],hi[1]),aspect="equal")
        ax.set_axis_off()
        if mask_grid: ax.set_title(f"DOY {day} | {MASKS[mask][0]}",fontsize=9.3)
    for ax in list(axes.flat)[len(panels):]: ax.set_axis_off()
    bar=fig.add_axes([.24,.125,.52,.024])
    all_y=pd.concat([s for _,_,s in panels])
    extend="both" if all_y.min()<40 and all_y.max()>250 else "min" if all_y.min()<40 else "max" if all_y.max()>250 else "neither"
    fig.colorbar(ScalarMappable(cmap=cmap,norm=norm),cax=bar,orientation="horizontal",extend=extend,label="Predicted yield (bu/acre)")
    title(fig,f"County corn yield forecasts | {year}" if mask_grid else f"Our ICDL predicted corn yield | {year} · DOY 241",
          stamp+f" | N={len(panels[0][2]):,} | Gray: no plotted forecast")
    fig.text(.065,.027,"Contiguous U.S. | "+source,fontsize=8,color=GRAY)
    return fig


def cohort_csv(path, years, ensemble):
    d=pd.read_csv(path,dtype={"FIPS":str})
    require_columns(d,["FIPS","year","doy","training_mask","testing_mask","predicted_yield"])
    d=d[d.year.isin(years)&d.training_mask.eq("SAME_YEAR_CDL")].copy()
    d["FIPS"]=d.FIPS.str.zfill(5)
    if not d.FIPS.str.fullmatch(r"\d{5}",na=False).all() or not np.isfinite(d.predicted_yield).all():
        raise ValueError("Invalid FIPS or yield in the map predictions.")
    if d.duplicated(["year","doy","testing_mask","FIPS"]).any():
        raise ValueError("Duplicate map prediction rows.")
    if ensemble and ("n_seeds" not in d or not d.n_seeds.eq(50).all()):
        raise ValueError("--ensemble-csv must contain 50-seed predictions.")
    return d


def seasonal_mask_summary(data, years, stamp):
    days=sorted(data.loc[data.year.isin(years)&data.doy.between(193,273),"doy"].unique())
    if not days: raise ValueError("No saved model scores from DOY 193–273.")
    fig,axes=plt.subplots(len(years),2,sharey="col",figsize=(11,1.50+2.52*len(years)),squeeze=False)
    legend = {}
    for i, year in enumerate(years):
        q=data[data.year.eq(year)&data.doy.isin(days)]
        if q.empty: raise ValueError(f"No in-season model scores for {year}.")
        nc=q.groupby("doy").n_test
        if not nc.nunique().eq(1).all():
            raise ValueError(f"Mask scores do not share county counts for {year}.")
        counts=nc.first().astype(int).to_dict()
        for ax,metric,ylabel in zip(axes[i],("r2","rmse"),("County yield R²","RMSE (bu/acre)")):
            for mask,(label,color,marker,ls) in MASKS.items():
                values=q[q.testing_mask.eq(mask)].set_index("doy")[metric].reindex(days)
                if values.notna().any():
                    line,=ax.plot(days,values,lw=1.65,color=color,marker=marker,ls=ls,ms=4,label=label)
                    legend[mask]=line
            ax.set_xticks(days,[f"{d}\n{(datetime(year,1,1)+timedelta(days=int(d)-1)):%b %d}\nN={counts[d]:,}"
                               if d in counts else f"{d}\n—" for d in days],fontsize=7.8)
            ax.margins(x=.058)
            style(ax,ylab=ylabel)
        axes[i,0].set_title(str(year),loc="left",weight="bold")
    title(fig,"Seasonal forecast skill by test mask",f"{year_label(years)} | DOY 193–273 | "+stamp)
    fig.legend([legend[m] for m in MASKS if m in legend],
               [MASKS[m][0] for m in MASKS if m in legend],frameon=False,loc="lower center",
               ncol=2 if len(years)==1 else 4,bbox_to_anchor=(.52,.014),fontsize=9)
    fig.text(.52,.088 if len(years)==1 else .063,"Forecast DOY, calendar date, and matched counties (N)",
             ha="center",fontsize=8.5,color=GRAY)
    finish_figure(fig,(.04,.14 if len(years)==1 else .09,.985,.88 if len(years)==1 else .92))
    return fig


def late_rmse_heatmap(data, years, stamp):
    q=data[data.doy.eq(273)]
    if not set(years)<=set(q.year): raise ValueError("Final model run lacks DOY 273 for a selected year.")
    order=list(MASKS)
    grid=q.pivot(index="testing_mask",columns="year",values="rmse").reindex(index=order,columns=years)
    a=grid.to_numpy(float)
    good=a[np.isfinite(a)]
    if not len(good): raise ValueError("No finite DOY 273 RMSE values.")
    lo,hi=float(good.min()),float(good.max())
    if lo==hi: lo,hi=max(0,lo-.5),hi+.5
    fig,ax=plt.subplots(figsize=(9,4.5))
    fig.subplots_adjust(left=.28,right=.90,bottom=.17,top=.84)
    palette=plt.get_cmap("YlGnBu").with_extremes(bad="#edf0f3")
    image=ax.imshow(a,aspect="auto",cmap=palette,vmin=lo,vmax=hi)
    for i,row in enumerate(a):
        for j,v in enumerate(row):
            ax.text(j,i,f"{v:.1f}" if np.isfinite(v) else "—",ha="center",va="center",
                    color="white" if np.isfinite(v) and (v-lo)/(hi-lo)>.55 else INK,weight="bold")
    labels=[]
    for y in years:
        counts=q.loc[q.year.eq(y),"n_test"].dropna().unique()
        labels.append(f"{y}\nN={int(counts[0]):,}" if len(counts)==1 else str(y))
    ax.set_xticks(range(len(years)),labels)
    ax.set_yticks(range(len(order)),[MASKS[m][0] for m in order])
    ax.tick_params(length=0,pad=6)
    for spine in ax.spines.values(): spine.set_visible(False)
    fig.colorbar(image,ax=ax,fraction=.052,pad=.025,label="RMSE (bu/acre)")
    title(fig,"Late-season RMSE by scenario and year","DOY 273 | "+stamp+" | lower is better")
    fig.text(.065,.035,"N is the number of evaluated counties. A dash means no saved score for that mask.",fontsize=8.5,color=GRAY)
    return fig


CORN_BELT = {"17","18","19","20","26","27","29","31","38","39","46","55"}
PANEL_DAYS = ((65,("PREVIOUS_CDL","FINAL_CDL")), (241,tuple(MASKS)))


def matched_checkpoint_panels(data, years):
    require_columns(data,["yield_bu_acre"])
    data=data[data.FIPS.str[:2].isin(CORN_BELT)]
    panels={}
    for year in years:
        parts={}
        for day,masks in PANEL_DAYS:
            for mask in masks:
                p=data[data.year.eq(year)&data.doy.eq(day)&data.testing_mask.eq(mask)]
                p=p.dropna(subset=["yield_bu_acre","predicted_yield"])
                p=p[np.isfinite(p.yield_bu_acre)&np.isfinite(p.predicted_yield)]
                if p.empty: raise ValueError(f"No paired predictions for {year}, DOY {day}, {MASKS[mask][0]}.")
                parts[day,mask]=p.set_index("FIPS")[["yield_bu_acre","predicted_yield"]]
        fips=sorted(set.intersection(*(set(p.index) for p in parts.values())))
        if len(fips)<2: raise ValueError(f"Fewer than two counties shared by both checkpoints for {year}.")
        actual=parts[65,"PREVIOUS_CDL"].loc[fips,"yield_bu_acre"]
        for (day,mask),p in parts.items():
            panel=p.loc[fips].copy()
            if not np.allclose(panel.yield_bu_acre,actual,rtol=0,atol=1e-8):
                raise ValueError(f"Saved observed yields disagree between panels for {year}.")
            panels[year,day,mask]=panel
    return panels


def checkpoint_panel_figure(panels, years, stamp, kind, basemap=None):
    is_map=kind!="scatter"
    names={"scatter":"Predicted versus observed county corn yields",
           "signed":"Signed county corn yield errors",
           "absolute":"Absolute county corn yield errors"}
    f=plt.figure(figsize=(12.3,2.75+2.90*len(years)),facecolor="white")
    title(f,names[kind],f"{year_label(years)} | {stamp} | same Corn Belt counties across panels within each year")
    top,bottom,gap=.858,.168,.105
    height=(top-bottom-gap)/2
    row_h=height/len(years)
    left,right=.112,.975
    if is_map:
        patches,ids,states,limits,source=basemap
        vmin,vmax=(-110,110) if kind=="signed" else (0,110)
        palette=plt.get_cmap("RdBu_r" if kind=="signed" else "YlOrRd").with_extremes(bad="#dddddd")
        scale=Normalize(vmin,vmax,clip=True)
        errors=np.concatenate([(p.predicted_yield-p.yield_bu_acre).to_numpy() for p in panels.values()])
        if kind=="absolute": errors=np.abs(errors)
        below,above=errors.min()<vmin,errors.max()>vmax
        extend="both" if below and above else "min" if below else "max" if above else "neither"
        if any(not set(p.index)<=set(ids) for p in panels.values()):
            raise ValueError("A predicted county is absent from the Corn Belt basemap.")
    else:
        values=np.concatenate([p.to_numpy().flatten() for p in panels.values()])
        low=25*min(1,math.floor(values.min()/25))
        high=25*max(10,math.ceil(values.max()/25))
    for b,(day,masks) in enumerate(PANEL_DAYS):
        upper=top-b*(height+gap)
        f.text(.54,upper+.047,f"DOY {day} | {'Earlier' if b==0 else 'Later'} checkpoint",
               ha="center",fontsize=11,weight="bold")
        width=(right-left)/len(masks)
        for c,mask in enumerate(masks):
            x=left+c*width
            f.text(x+width/2,upper+.016,MASKS[mask][0],ha="center",fontsize=9,weight="bold")
            for r,year in enumerate(years):
                y=upper-(r+1)*row_h
                p=panels[year,day,mask]
                if c==0:
                    f.text(.065,y+row_h/2,f"{year}\nN = {len(p):,}",ha="center",va="center",weight="bold",fontsize=9)
                ax=f.add_axes([x+.012,y+.025*row_h,width-.024,.89*row_h])
                obs,pred=p.yield_bu_acre,p.predicted_yield
                if is_map:
                    e=pred-obs
                    if kind=="absolute": e=e.abs()
                    ax.add_collection(PatchCollection(states,facecolors="#dddddd",edgecolors="none",rasterized=True))
                    colors=palette(scale(e.reindex(ids).to_numpy(float)))
                    ax.add_collection(PatchCollection(patches,facecolors=colors,edgecolors="#b4b4b4",linewidths=.13,rasterized=True))
                    ax.add_collection(PatchCollection(states,facecolors="none",edgecolors="#5d6670",linewidths=.45))
                    lo,hi=limits
                    ax.set(xlim=(lo[0],hi[0]),ylim=(lo[1],hi[1]),aspect="equal")
                    ax.set_axis_off()
                else:
                    ax.plot([low,high],[low,high],ls="--",lw=.75,color=GRAY,zorder=1)
                    ax.scatter(obs,pred,s=8,color=MASKS[mask][1],alpha=.48,edgecolors="none",rasterized=True)
                    ax.set(xlim=(low,high),ylim=(low,high),aspect="equal")
                    rmse=np.sqrt(np.square(pred-obs).mean())
                    sst=np.square(obs-obs.mean()).sum()
                    score=f"{1-np.square(pred-obs).sum()/sst:.3f}" if sst>0 else "—"
                    ax.text(.045,.955,f"R² = {score}\nRMSE = {rmse:.2f}",transform=ax.transAxes,ha="left",va="top",
                            fontsize=7.25,bbox=dict(facecolor="white",alpha=.84,edgecolor="none",pad=2))
                    ax.grid(color=GRID,lw=.65); ax.set_axisbelow(True)
                    ax.tick_params(labelsize=7.2,length=0,pad=3)
                    if c: ax.tick_params(labelleft=False)
                    if r<len(years)-1: ax.tick_params(labelbottom=False)
    if is_map:
        cb=f.add_axes([.30,.103,.50,.017])
        f.colorbar(ScalarMappable(norm=scale,cmap=palette),cax=cb,orientation="horizontal",extend=extend,
                   label="Predicted − observed (bu/acre)" if kind=="signed" else "Absolute forecast error (bu/acre)")
        f.text(.065,.029,"Gray: no scored forecast | "+source,fontsize=8,color=GRAY)
    else:
        f.text(.515,.107,"Observed yield (bu/acre)",ha="center",fontsize=9)
        f.text(.033,.49,"Predicted yield (bu/acre)",ha="center",va="center",rotation=90,fontsize=9)
        f.text(.065,.035,"Dashed line: perfect agreement. Panel RMSE is in bu/acre.",fontsize=8.5,color=GRAY)
    return f



def make_plots(args):
    years=sorted(set(args.years))
    panel_years=sorted(set(args.panel_years or ([y for y in years if y in (2024,2025)] if len(years)>1 else years) or years))
    if not set(panel_years)<=set(years): raise ValueError("--panel-years must be a subset of the selected years.")
    run,cfg=select_run(args.run,years)
    stamp=f"Final yield model | seed {cfg.get('seed','?')} | {cfg.get('xgb_parameters',{}).get('n_estimators','?')} trees"
    run_metrics=table(run/"model_comparison_metrics.csv")
    require_columns(run_metrics,["training_mask","testing_mask","year","doy","n_test","r2","rmse"])
    run_metrics=run_metrics[run_metrics.year.isin(years)&run_metrics.training_mask.eq("SAME_YEAR_CDL")&run_metrics.testing_mask.isin(MASKS)]
    if set(run_metrics.year)!=set(years) or run_metrics.duplicated(["year","doy","testing_mask"]).any():
        raise ValueError("The selected run has missing or duplicate mask scores.")
    out=args.output_dir or run/"dossier_figures"/("_".join(map(str,years)))
    out.mkdir(parents=True,exist_ok=True)
    print(f"Reading {run.resolve()}"); print(f"Writing {out.resolve()}")
    status=[]; failed=False
    book=PdfPages(out/"dossier_figures.pdf") if args.pdf else None

    def record(name, state, source, note=""):
        nonlocal failed
        failed |= state=="failed"
        status.append(dict(figure=name,status=state,source=source,note=note))
        print(f"{state.upper()} {name}"+(f": {note}" if note else ""))

    def make(name, factory, source):
        try:
            fig=factory()
            try:
                fig.savefig(out/(name+".png"),dpi=args.dpi)
                if book is not None: book.savefig(fig)
            finally:
                plt.close(fig)
            record(name,"written",source)
        except (OSError,ValueError,KeyError,TypeError,BadZipFile) as exc:
            plt.close("all")
            record(name,"failed",source,str(exc))

    def copy_rank(ref):
        name="03_ranked_feature_sets_archived"
        payload=ref("ranking_archived.png")
        (out/(name+".png")).write_bytes(payload)
        if book is not None:
            fig,ax=plt.subplots(figsize=(11,7.5))
            ax.imshow(plt.imread(io.BytesIO(payload),format="png"));ax.axis("off")
            book.savefig(fig,bbox_inches="tight");plt.close(fig)
        record(name,"archived",str(args.references),"Original four-year image; use --ablation-metrics to redraw from scores.")

    refs=None
    try:
        if args.references.is_file():
            refs=ZipFile(args.references)
        def ref(name):
            if refs is None: raise ValueError(f"Missing {args.references}. Save the companion ZIP beside the script.")
            return refs.read(name)
        def saved(name):
            return table(io.BytesIO(ref(name)))
        seasonal_stamp=f"{year_label(years)} | saved feature experiment | seed 42, 200 trees | Final CDL hindsight"

        for y in years:
            make(f"09_forecast_masks_{y}",lambda y=y:mask_curves(run_metrics,y,stamp),str(run))
        make("10_doy273_skill_vs_trend",lambda:doy273(run_metrics,years,stamp),str(run))
        make("14_seasonal_forecast_skill_by_mask",lambda:seasonal_mask_summary(run_metrics,years,stamp),str(run))
        make("15_doy273_rmse_heatmap",lambda:late_rmse_heatmap(run_metrics,years,stamp),str(run))

        prediction_file=args.ensemble_csv or run/"county_predictions.csv"
        mapstamp="Saved 50-seed ensemble" if args.ensemble_csv else stamp
        pred,panels=None,None
        if prediction_file.is_file():
            pred=cohort_csv(prediction_file,years,bool(args.ensemble_csv))
            try:
                panels=matched_checkpoint_panels(pred,panel_years)
            except (ValueError,KeyError) as exc:
                for name in ("16_predicted_vs_observed","17_signed_error_maps","18_absolute_error_maps"):
                    record(name,"skipped",str(prediction_file),str(exc))
        else:
            record("16_to_18_checkpoint_comparisons","skipped",str(prediction_file),"County predictions file not found.")
        if panels is not None:
            make("16_predicted_vs_observed",lambda:checkpoint_panel_figure(panels,panel_years,mapstamp,"scatter"),str(prediction_file))
            if refs is not None:
                belt_map=decode_boundaries(ref("conus_boundaries_5070.json.gz"),CORN_BELT)
                make("17_signed_error_maps",lambda:checkpoint_panel_figure(panels,panel_years,mapstamp,"signed",belt_map),str(prediction_file))
                make("18_absolute_error_maps",lambda:checkpoint_panel_figure(panels,panel_years,mapstamp,"absolute",belt_map),str(prediction_file))
            else:
                record("17_and_18_error_maps","skipped",str(args.references),"The companion ZIP provides the map boundaries.")
        gainfile=run/"feature_importance"/"feature_importance.csv"
        if gainfile.is_file():
            gains=table(gainfile)
            for y in years: make(f"11_training_gain_{y}",lambda y=y:gain_figure(gains,y,stamp,args.top),str(gainfile))
        else: record("11_training_gain","skipped",str(gainfile),"Saved training feature importance file not found.")

        if refs is not None:
            make("04_expanding_trend_vs_five_year_average",lambda:history_pair(saved("history.csv"),years),str(args.references))
            make("05_yield_history_county_coverage",lambda:coverage(saved("history.csv"),years),str(args.references))
            make("06_vegetation_vs_historical_trend",lambda:per_year_tracks(
                saved("vegetation_vs_trend.csv"),years,["TREND_ONLY","VEGETATION_ONLY","FULL"],
                "When does vegetation improve on the historical trend?",seasonal_stamp),str(args.references))
            make("07_yield_vs_yield_anomaly",lambda:target_comparison(saved("yield_target.csv"),years,seasonal_stamp),str(args.references))
            make("08_seasonal_feature_performance",lambda:experiment_tracks(
                saved("seasonal.csv"),years,["VEGETATION_ONLY","ANOMALIES_ONLY","VEG_HISTORY","VEG_ANOM_HISTORY",
                "VEG_ANOM_HISTORY_YEAR","VEG_ANOM_HISTORY_YEAR_WEATHER","FULL"],
                "How forecast performance changes through the season",seasonal_stamp),str(args.references))
            make("12_same_window_five_year_test",lambda:history_pair(saved("same_window.csv"),years,short_window=True),str(args.references))
            make("12b_historical_trend_r2",lambda:historical_skill(saved("historical_skill.csv"),years),str(args.references))
            make("08b_vegetation_anomaly_head_to_head",lambda:experiment_tracks(
                saved("seasonal.csv"),years,["VEG_HISTORY","VEG_ANOM_HISTORY"],
                "Do vegetation anomalies improve the yield forecast?",seasonal_stamp),str(args.references))
            basemap=decode_boundaries(ref("conus_boundaries_5070.json.gz"))
            for y in (years if pred is not None else []):
                if not (pred.year.eq(y)&pred.doy.eq(241)&pred.testing_mask.eq("CLEAN_REBUILT")).any():
                    record(f"01_conus_our_icdl_{y}","skipped",str(prediction_file),"No saved Our ICDL forecast at DOY 241.")
                    continue
                make(f"01_conus_our_icdl_{y}",lambda y=y:map_figure(pred,y,basemap,mapstamp),str(prediction_file))
                if args.mask_maps: make(f"01b_conus_mask_comparison_{y}",lambda y=y:map_figure(pred,y,basemap,mapstamp,True),str(prediction_file))
        else:
            record("01_and_04_to_08_and_12","skipped",str(args.references),"Missing companion ZIP with boundaries and saved experiments.")

        if args.shap_csv or refs is not None:
            shap=table(args.shap_csv) if args.shap_csv else saved("mask_shap.csv")
            for y in years:
                source=str(args.shap_csv or args.references)
                if y in set(shap.year):
                    make(f"02_forecast_mask_shap_{y}",lambda y=y:shap_figure(shap,y,args.top,args.native_shap),source)
                else: record(f"02_forecast_mask_shap_{y}","skipped",source,"No saved mask SHAP experiment for this year; use --shap-csv if available.")
        else: record("02_forecast_mask_shap","skipped",str(args.references),"Supply --shap-csv or the companion ZIP.")

        if args.ablation_metrics or (refs is not None and "paired_metrics.csv" in refs.namelist()):
            if args.ablation_metrics:
                p=args.ablation_metrics/"paired_metrics.csv" if args.ablation_metrics.is_dir() else args.ablation_metrics
                a=table(p)
                source=str(p)
            else:
                a=saved("paired_metrics.csv")
                source=f"{args.references} :: paired_metrics.csv"
            make("03_ranked_feature_sets",lambda:rank_figure(a,years),source)
            for metric in ("rmse","r2"): make(f"03b_feature_removals_{metric}",lambda metric=metric:removals(a,years,metric),source)
        elif refs is not None and tuple(years)==YEARS:
            copy_rank(ref)
        else:
            record("03_ranked_feature_sets","skipped","","Use --ablation-metrics with the original paired_metrics.csv to redraw a year subset.")
        p=args.top_feature_metrics
        if p is None:
            base=Path(__file__).resolve().parent/"top_feature_results"
            candidates=(base/"metrics_by_mask.csv",base/"figures"/args.top_mask/"top_feature_r2_by_year.csv")
            p=next((f for f in candidates if f.is_file()),None)
        if p is not None:
            if p.is_dir(): p=p/"metrics_by_mask.csv"
            data=table(p)
            d=data[data.testing_mask.eq(args.top_mask)] if "testing_mask" in data else data
            if "comparison" in d:
                if d.comparison.eq("all_three").any(): d=d[d.comparison.eq("all_three")]
                elif d.comparison.nunique()!=1: raise ValueError("Top features CSV has more than one county comparison cohort.")
            d=d[d.doy.ge(193)]
            make("13_top_5_10_15_features",lambda:per_year_tracks(
                d,years,["TOP_5","TOP_10","TOP_15","FULL"],"How many predictors does the yield model need?",
                f"{MASKS[args.top_mask][0]} | saved predictor-count experiment | DOY 193 onward"),str(p))
        else:
            record("13_top_5_10_15_features","skipped","","Supply the saved top_feature_results folder or CSV with --top-feature-metrics.")
    finally:
        if book is not None: book.close()
        if refs is not None: refs.close()
        pd.DataFrame(status,columns=["figure","status","source","note"]).to_csv(out/"figure_manifest.csv",index=False)
    return failed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=Path,default=Path("yield_model_results"),help="Exact final model run directory, or its parent to select the latest run covering the requested years.")
    parser.add_argument("--years",nargs="+",type=int,choices=YEARS,default=list(YEARS))
    parser.add_argument("--year",type=int,choices=YEARS,help="Shortcut for --years YEAR.")
    parser.add_argument("--output-dir",type=Path,help="Default: dossier_figures inside the model run.")
    parser.add_argument("--references",type=Path,default=Path(__file__).resolve().with_name("dossier_figure_inputs.zip"))
    parser.add_argument("--panel-years",nargs="+",type=int,choices=YEARS,
                        help="Years for the DOY 65/241 maps and scatterplots. Default: 2024–2025 or the selected single year.")
    parser.add_argument("--ensemble-csv",type=Path,help="Use saved 50-seed county predictions for maps and scatterplots.")
    parser.add_argument("--mask-maps",action="store_true",help="Also output the DOY 65/241 multi-mask map.")
    parser.add_argument("--shap-csv",type=Path,help="Override the bundled inference_feature_importance.csv.")
    parser.add_argument("--native-shap",action="store_true",help="Use each mask's own available counties at DOY 241 (where saved).")
    parser.add_argument("--ablation-metrics",type=Path,help="Override the companion ZIP's paired_metrics.csv for the 19-model ranking and removal figures.")
    parser.add_argument("--top-feature-metrics",type=Path,help="Saved top-feature experiment folder, metrics_by_mask.csv or top_feature_r2_by_year.csv.")
    parser.add_argument("--top-mask",choices=MASKS,default="CLEAN_REBUILT")
    parser.add_argument("--top",type=int,default=12,help="Number of importance bars per panel.")
    parser.add_argument("--dpi",type=int,default=250)
    parser.add_argument("--pdf",action="store_true",help="Also collect the figures into one PDF.")
    args=parser.parse_args()
    if args.year is not None: args.years=[args.year]
    if args.top<1 or args.dpi<1: parser.error("--top and --dpi must be positive.")
    try:
        if make_plots(args): parser.exit(1,"Some figures failed. See figure_manifest.csv for details.\n")
    except (OSError,ValueError,TypeError,KeyError,BadZipFile) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
