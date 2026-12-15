"""Translate supported question patterns into bounded, inspectable calculations."""
import re
import pandas as pd
from analysis import kind, words, additive, permitted, describe, dictionary
from analytics_engine import explore, registry
from decisions import arithmetic_scenario


def tokens(text):
    aliases={"dept":"department","depts":"department","categories":"category","expenses":"expense"}
    return {aliases.get(w,w.rstrip("s") if len(w)>3 and w.endswith("s") and not w.endswith("ss") else w) for w in words(text)}


def dispatch(frame,q,context,forecast,evaluation,xai):
    from questions import result, unsupported
    decline="decline" in q
    if decline and "contribut" in q:
        q=q.replace("decline","change")
    plan={"version":2,"source":"historical","filters":{}}
    def fail(msg):
        return unsupported(msg,plan)
    def done(text,data,intent="analysis",source="observed_dataset"):
        plan.update(intent=intent,source=source)
        return result(text,plan,data,source,plan.copy())
    if re.search(r"\b(delete|drop|insert|update|exec|attach|pragma|truncate|import|select\s+\*)\b|ignore (?:all|previous)|://|;|__|[\\/]{2}",q):
        return fail("Only read-only analytical questions are supported.")
    if q in ("reset","reset context","start over"):
        return result("Previous filters and measure cleared.",plan,{},"conversation")
    if "selected" in q and forecast and forecast.get("winner_model") and str(forecast.get("winner_model","")).casefold() in q:
        e=forecast.get("winner_evidence",{})
        if not all(e.get(k) is not None for k in ("metric","winner_score","baseline_score","baseline_improvement_percent")):
            return fail("Model selection evidence unavailable")
        return done(f"{forecast['winner_model']} ranked first by holdout {e['metric']}. Error {e['winner_score']} against baseline {e['baseline_score']} ({e['baseline_improvement_percent']}% improvement).",e,"selection","forecast_report")
    if any(w in q for w in ("predict","forecast","future","xai","explain model","why model")):
        if any((tokens(c)-{"is","has","id"})&tokens(q) for c in frame if kind(frame[c]) in ("identifier","categorical","boolean")):
            return fail("The saved forecast is aggregate only. Segment forecasts are unavailable.")
        return None
    if "recommend" in q:
        decision=(evaluation or {}).get("decision",{})
        if forecast and not permitted(evaluation,xai):
            return done("Restrict decisions to historical observations. Obtain validation covering the requested horizon before predictive use.",decision,"validation_review","evaluation_report")
        missing=int(frame.isna().sum().sum())
        return done(f"Investigate {missing} missing cells before acting." if missing else "No missing cells detected. Choose a measure and segment to assess concentration.",{"records":len(frame),"missing":missing},"quality_review")
    if any(s in q for s in ("profit","margin","order value","budget remaining","net income")):
        if re.search(r"\b(by|where|for|in|only)\b|\d{4}",q):
            return fail("Derived metrics currently cover all records. Remove grouping and filters.")
        title=next(t for t in ("Profit margin","Average order value","Budget remaining","Net income","Profit") if t.casefold() in q or (t=="Profit margin" and "margin" in q) or (t=="Profit" and "profit" in q) or (t=="Average order value" and "order value" in q))
        if title=="Profit" and any(c.casefold()=="profit" and kind(frame[c])=="numeric" for c in frame):
            title="Total "+next(c for c in frame if c.casefold()=="profit")
        metric=next((x for x in registry(frame,dictionary(frame)) if x["name"]==title),None)
        if not metric:
            return fail("Profit margin requires revenue and matching profit or cost values with positive total revenue." if title=="Profit margin" else "Required matched measures or order identifiers are missing.")
        return done(f"{title} = {metric['value']:,.4f} {metric['unit']}",metric,"derived_metric")
    if "relationship" in q or "correlat" in q:
        if re.search(r"\b(in|where|for|only)\b|\d{4}",q):
            return fail("Relationship analysis covers the full dataset. Remove filters.")
        return None
    kinds={c:kind(frame[c]) for c in frame}
    dates=[c for c in frame if kinds[c]=="datetime"]
    nums=[c for c in frame if kinds[c]=="numeric"]
    keys=tokens(q)
    def matches(c):
        terms=tokens(c)-{"id","code","is","has","weekly","daily","monthly","annual","total"}
        if kinds[c]=="boolean" and c.casefold().startswith("is") and c[2:].casefold() in keys:
            return True
        return bool(terms and terms<=keys) or bool(re.search(r"(?<!\w)"+re.escape(c.casefold())+r"(?!\w)",q))
    measures=[c for c in nums if matches(c)]
    dims=[c for c in frame if kinds[c] in ("categorical","identifier","boolean","text_or_identifier") and matches(c)]
    follow=q.startswith(("now ","compare them","show this","which one","and ","what about","only ","group by"))
    if follow:
        plan.update({k:v for k,v in context.items() if k in ("measure","dimensions","filters","operation","grain","limit","order","start","end")})
    if len(measures)>1:
        return fail("Choose one measure from "+", ".join(measures))
    if "box plot" in q and len(dims)!=1:
        return fail("Select one grouping dimension for the box plots.")
    if "box plot" in q and len(dims)==1:
        dim=dims[0]
        selected=re.search(r"\b(?:for|across)\s+[\w]+\s+(\d+(?:\s*(?:,|and)\s*\d+)*)",q)
        if selected:
            ids=re.findall(r"\d+",selected[1])
            matches_rows=frame[dim].astype(str).isin(ids)
            if frame.loc[matches_rows,dim].nunique()!=len(set(ids)):
                return fail("Choose existing group values.")
            plan["filters"]={dim:ids}
            frame=frame.loc[matches_rows]
    if "box plot" not in q and re.search(r"\b(where|for|in|only)\b",q) and not any(t in q for t in ("change","increase","decrease")):
        matched=False
        for c in dims[:]:
            names=[re.escape(c.casefold()),*map(re.escape,tokens(c)-{"is","id"})]
            match=re.search(r"\b(?:where|for|in|only)\s+(?:"+"|".join(names)+r")\s*(?:=|is\s+)?\s*([a-z0-9_-]+)\b",q)
            if match:
                choices=frame[c].dropna().astype(str).unique()
                value=[x for x in choices if x.casefold()==match[1]]
                if len(value)!=1:
                    return fail("Choose an exact value for "+c)
                plan["filters"]={**plan["filters"],c:value}
                dims.remove(c)
                matched=True
        if not matched and not re.search(r"\b(?:in|for|only)\s+(?:show\s+)?(?:19|20)\d\d\b",q):
            return fail("Specify the filter column and exact value in Explore.")
    if dims and "how many" in q and not measures and not plan["filters"] and not re.search(r"\b\d{4}\b",q):
        counts={d:int(frame[d].nunique()) for d in dims}
        return done(", ".join(f"{d} = {n}" for d,n in counts.items()),{"counts":counts,"formula":"COUNT DISTINCT excluding missing values","rows":len(frame)},"distinct")
    if re.search(r"\b(best|worst|better|poorly)\b",q) and not measures:
        return fail("Which measure and comparison rule should define performance?")
    if not measures and not plan.get("measure") and len(nums)==1 and re.search(r"top |lowest|highest|pareto|contribut|unusual|across years|negative|zero",q):
        measures=nums
    m=measures[0] if measures else plan.get("measure")
    if not m:
        if any(t in q for t in ("improving","average","total","highest","lowest","best","rank")):
            return fail("Choose a numeric measure and calculation. Available measures: "+(", ".join(nums[:8]) or "none"))
        return None
    if re.search(r"\b(inventory|promotion|discount|costs?|expenses?|revenue|sales|profit|income)\b",q) and not any(matches(c) for c in nums):
        return fail("Name a measure available in this dataset.")
    if re.search(r"\b(why|caused|cause|because|excluding|except|greater|less than|above|below)\b|[<>]",q):
        return fail("This condition or causal question is unsupported. Use exact values in Explore.")
    if ((plan["filters"] and "box plot" not in q) or re.search(r"\b\d{4}\b",q)) and re.search("negative|zero|distribution|histogram|describe|statistics|box plot|hypothetical|increase|decrease",q):
        return fail("Use Explore for filtered calculations. This question requires an unfiltered selection.")
    if ("distribution" in q or "histogram" in q or "describe" in q or "statistics" in q) and not dims:
        info=describe(frame,m)
        return done(f"{m} has {info['count']:,} observed values. Median {info['statistics'].get('median')}.",info,"profile")
    if dims and re.search("negative|zero|hypothetical|increase|decrease",q):
        return fail("This calculation currently supports one ungrouped measure.")
    if "negative" in q or "zero" in q:
        n=int((frame[m]<0 if "negative" in q else frame[m]==0).sum())
        return done(f"{n:,} {'negative' if 'negative' in q else 'zero'} observations of {m}.",dict(value=n,observed=int(frame[m].count())),"sign_count")
    pct=re.search(r"(\d+(?:\.\d+)?)\s*%",q)
    if pct and re.search("increase|decrease|hypothetical",q):
        data=arithmetic_scenario(frame,m,float(pct[1])*(-1 if "decrease" in q else 1))
        return done(f"Hypothetical total {data['scenario_total']:,.2f} from {data['baseline_total']:,.2f}. This is an arithmetic assumption.",data,"scenario","hypothetical")
    if "trend" in q and any(matches(c) for c in dates) and not re.search("month|year|quarter|week|daily",q):
        return None
    if re.search(r"\b(change|growth)\b",q) and not (dims or plan.get("dimensions")) and not re.search(r"daily|weekly|monthly|quarterly|yearly",q):
        return fail("Specify a time interval or a dimension and two dates.")
    op=next((v for k,v in [("average","mean"),("mean","mean"),("median","median"),("minimum","min"),("maximum","max"),("volatil","std"),("count","count"),("total","sum"),("sum","sum")] if k in q),plan.get("operation","sum"))
    if not follow and not re.search(r"minimum|maximum|top|bottom|total|sum|mean|average|median|count|highest|lowest|compar|pareto|trend|week|month|year|quarter|contribut|unusual|box plot|volatil|change",q):
        return fail("Specify a calculation such as mean, median or total.")
    if len(dims)>2:
        return fail("Choose at most two grouping columns.")
    if "them" in q and context.get("entities"):
        plan["filters"]={**plan["filters"],context["dimensions"][0]:context["entities"]}
    if re.search(r"\bby\b",q) and not dims and not any(matches(c) for c in dates) and not re.search(r"by (?:total|mean|average|month|year|week|quarter|day)",q):
        return fail("Name an available grouping column.")
    if not dims and (follow or not plan["filters"]):
        dims=plan.get("dimensions",[])
    date=dates[0] if len(dates)==1 else None
    year=re.search(r"\b(19\d\d|20\d\d)\b",q)
    stamps=re.findall(r"\b\d{4}-\d\d-\d\d\b",q)
    if len(stamps)>2 or (not stamps and len(re.findall(r"\b(?:19|20)\d\d\b",q))>1):
        return fail("Choose a single year or an explicit start and end date.")
    if stamps:
        plan.update(start=stamps[0],end=stamps[-1])
    elif year:
        plan.update(start=year[1]+"-01-01",end=year[1]+"-12-31")
    grain=next((g for k,g in [("month","month"),("quarter","quarter"),("year","year"),("week","week"),("daily","day")] if k in q.replace(m.casefold(),"")),plan.get("grain"))
    rank=re.search(r"lowest|highest|top |bottom |volatil",q)
    amount=re.search(r"(?:top|bottom)\s+(\d+|one|five|ten|three)",q)
    limit=int({"one":1,"three":3,"five":5,"ten":10}.get(amount[1],amount[1])) if amount else plan.get("limit",200 if grain or "pareto" in q else 10)
    plan.update(measure=m,dimensions=dims,operation=op,limit=limit,date=date,grain=grain,
                order=("asc" if re.search("lowest|bottom",q) else "desc") if rank or not grain else "time")
    if "growth" in q:
        if len(dims)!=1 or not date or not additive(m):
            return fail("Growth requires a single dimension, date and additive measure.")
        selection=frame
        for col,items in plan["filters"].items():
            selection=selection[selection[col].astype(str).isin(items)]
        if follow and context.get("entities") and dims==context.get("dimensions"):
            selection=selection[selection[dims[0]].astype(str).isin(context["entities"])]
            plan["filters"]={**plan["filters"],dims[0]:context["entities"]}
        dates=pd.to_datetime(selection[date],errors="coerce")
        keep=dates.notna()
        if plan.get("start"):
            keep &= dates>=pd.Timestamp(plan["start"])
        if plan.get("end"):
            keep &= dates<pd.Timestamp(plan["end"])+pd.Timedelta(days=1)
        first,last=dates[keep].min(),dates[keep].max()
        if not first<last:
            return fail("Select at least two observed dates.")
        groups=selection.groupby([dates,selection[dims[0]]])[m].sum(min_count=1)
        pair=pd.concat([groups.loc[first],groups.loc[last]],axis=1,keys=["start","end"]).dropna()
        pair=pair[pair.start>0]
        if pair.empty:
            return fail("No groups have a positive starting total and both dates.")
        growth=(100*(pair.end-pair.start)/pair.start).sort_values(ascending=plan["order"]=="asc")
        rows=[dict(group=str(k),value=float(v),start=float(pair.loc[k,"start"]),end=float(pair.loc[k,"end"])) for k,v in growth.head(limit).items()]
        plan.update(operation="growth")
        return done(f"{rows[0]['group']} grew by {rows[0]['value']:.2f}% from {first.date()} to {last.date()}. Only matched groups with positive starts included.",dict(rows=rows,formula="100 * (end - start) / start",chart="bar"),"growth")
    if "box plot" in q and len(dims)==1:
        plan.update(operation="quantiles")
        groups=frame.groupby(dims[0])[m]
        summary=groups.quantile([0,.25,.5,.75,1]).unstack().dropna()
        rows=[dict(group=str(i),low=a,q1=b,median=c,q3=d,high=e) for i,(a,b,c,d,e) in summary.head(100).iterrows()]
        if not rows:
            return fail("No groups have observed measurements.")
        return done(f"Five-number summaries for {len(rows)} of {len(summary)} groups. Extremes are observed minima and maxima.",dict(rows=rows,chart="box"),"distribution")
    if ("across years" in q or "last year" in q) and (not date or dims or plan["filters"] or year):
        return fail("Compare unfiltered years with one date field, or specify an explicit range in Explore.")
    if date and ("across years" in q or "last year" in q):
        times=pd.to_datetime(frame[date],errors="coerce")
        totals=frame[m].groupby([times.dt.year,times.dt.month]).sum(min_count=1).unstack(0)
        counts=times.groupby([times.dt.year,times.dt.month]).nunique().unstack(0)
        common=totals.dropna().index.intersection(counts[counts.nunique(axis=1)==1].index)
        if len(totals.columns)<2 or not len(common) or not additive(m):
            return fail("No comparable months with equal observed date counts across years.")
        rows=[dict(group=str(int(y)),value=float(v)) for y,v in totals.loc[common].sum().items()]
        return done("Compared months with equal observed date counts. Coverage within months can differ.",dict(months=common.tolist(),rows=rows,chart="bar"),"comparison")
    if date and "change" in q and dims:
        stamps=re.findall(r"\d{4}-\d\d-\d\d",q)
        if not stamps and context.get("start") and context.get("end"):
            stamps=[context["start"],context["end"]]
        for c,items in plan["filters"].items():
            frame=frame[frame[c].astype(str).isin(items)]
        if len(stamps)!=2 or stamps[0]>=stamps[1] or len(dims)!=1 or not additive(m):
            return fail("Select one dimension and two dates in YYYY-MM-DD format for the change.")
        dt=pd.to_datetime(frame[date],errors="coerce").dt.normalize()
        chosen=dt.isin(pd.to_datetime(stamps))
        dt=dt[chosen].dt.strftime("%Y-%m-%d")
        pivot=frame.loc[chosen,m].groupby([frame.loc[chosen,dims[0]],dt],dropna=False).sum(min_count=1).unstack()
        if not set(stamps)<=set(pivot):
            return fail("Both dates must be present.")
        delta=pivot[stamps[1]].fillna(0)-pivot[stamps[0]].fillna(0)
        total=float(delta.sum())
        if decline and total>=0:
            return fail("The overall selected total did not decline. Choose another period.")
        amount=re.search(r"\b(three|five|ten|[1-9]\d?)\s+\w+",re.sub(r"\d{4}-\d\d-\d\d","",q))
        size=int({"three":3,"five":5,"ten":10}.get(amount[1],amount[1])) if amount else 200
        ranked=delta[delta<0] if decline else delta
        ranked=ranked.sort_values(ascending=total<=0).head(size)
        rows=[dict(group=str(k),value=float(v),percent_of_net=100*float(v)/total if total else None) for k,v in ranked.items()]
        return done(f"Overall change {total:,.2f}. Absent groups contribute zero to the observed totals. Offsetting gains can make shares exceed 100%.",dict(dates=stamps,rows=rows,chart="waterfall",total_change=total),"change")
    if len(dims)==1 and kinds[dims[0]]=="boolean" and date and "compar" in q and additive(m):
        if year or plan["filters"]:
            return fail("This comparison supports all observed dates. Remove filters.")
        by=frame.groupby([dims[0],date])[m].sum(min_count=1).dropna().groupby(level=0)
        rows=[dict(group=str(k),value=float(v.mean()),periods=len(v),total=float(v.sum())) for k,v in by]
        return done(f"Mean {m} per observed date by {dims[0]} — "+", ".join(f"{r['group']} {r['value']:,.2f} ({r['periods']} dates)" for r in rows),dict(rows=rows,chart="bar",formula="Mean of date totals within flag"),"flag_comparison")
    if "contribution" in q and len(dims)==2 and not grain:
        parts=[explore(frame,dict(plan,dimensions=[c],limit=200)) for c in dims]
        return done("Separate shares of the selected total for "+" and ".join(dims)+".",dict(**parts[0],secondary=parts[1]),"contributions")
    data=explore(frame,plan.copy())
    if "bar chart" in q:
        data["chart"]="bar"
    if "monthly" in q and "yearly" in q:
        data["annual"]=explore(frame,dict(plan,grain="year"))["rows"]
    if len(dims)==1 and not grain:
        plan["entities"]=[r["group"] for r in data["rows"]]
    if "unusual" in q and not data.get("anomalies"):
        return fail("Choose a time interval with at least four observations for anomaly analysis.")
    if "unusual" in q and data.get("anomalies"):
        return done(f"{data['anomalies']['count']} unusual periods outside the 1.5 IQR fences.",data,"anomalies")
    if "pareto" in q and not data.get("groups_to_threshold"):
        return fail("Pareto requires nonnegative descending totals and a positive denominator.")
    if "pareto" in q and data.get("groups_to_threshold"):
        data["chart"]="pareto"
        return done(f"{data['groups_to_threshold']} of {data['groups']} groups account for at least 80% of {m}.",data,"pareto")
    first=data["rows"][0]
    data["value"]=first["value"]
    label="Lowest" if plan["order"]=="asc" else "First period" if plan["order"]=="time" else "Highest" if dims or grain else "Overall"
    return done(f"{label} {op} of {m} — {first['group']} = {first['value']:,.4f} across a selection of {data['records']:,} rows. "+" to ".join(data["period"]),data,"aggregation")
