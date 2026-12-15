"""Bounded server-side business calculations over detailed observations."""
import numpy as np
import pandas as pd
from analysis import additive, kind, words, number


def registry(frame, schema):
    items = []
    def add(name, value, formula, cols, count, unit="source units"):
        if number(value) is not None:
            items.append(dict(name=name, value=number(value), formula=formula, columns=cols,
                              observations=int(count), unit=unit, status="available", scope="all records",
                              definition=f"{name} over records with observed inputs",
                              aggregation=formula,filters={},time_grain="full selection"))
    measures = []
    for col in schema:
        c = col["name"]
        if col["role"] in ("dimension","identifier"):
            add("Distinct "+c,col["unique"],f"COUNT DISTINCT({c})",[c],col["non_missing"],"distinct values")
        if col["semantic_type"]=="numeric":
            s=frame[c].dropna()
            if s.empty:
                continue
            if additive(c):
                measures.append(c)
                add("Total "+c,s.sum(),f"SUM({c})",[c],len(s))
            add("Mean "+c,s.mean(),f"MEAN({c})",[c],len(s))
            add("Median "+c,s.median(),f"MEDIAN({c})",[c],len(s))
    def match(names, pool):
        hits=[c for c in pool if set(words(c)) & set(names.split())]
        return hits[0] if len(hits)==1 else None
    revenue=match("revenue sales",measures)
    cost=match("cost costs",measures)
    profit=match("profit",measures)
    orders=match("order transaction invoice",[c["name"] for c in schema if c["role"]=="identifier"])
    customer=match("customer client buyer",[c["name"] for c in schema if c["role"] in ("identifier","dimension")])
    if customer and orders and orders!=customer:
        pair=frame[[customer,orders]].dropna()
        if len(pair) and pair.groupby(orders)[customer].nunique().max()==1:
            freq=pair.groupby(customer)[orders].nunique()
            add("Repeat customer rate",100*(freq>1).mean(),
                f"100 * customers with multiple distinct {orders} / distinct {customer}",list(pair),len(pair),"%")
            add("Purchase frequency",freq.mean(),f"COUNT DISTINCT({orders}) / COUNT DISTINCT({customer})",list(pair),len(pair),"orders per customer")
    if revenue and (profit or cost) and revenue!=(profit or cost):
        pair=frame[[revenue,profit or cost]].dropna()
        if len(pair):
            total=pair[revenue].sum()
            net=pair[profit].sum() if profit else total-pair[cost].sum()
            formula=f"SUM({profit})" if profit else f"SUM({revenue}) - SUM({cost})"
            if not profit:
                add("Profit",net,formula,list(pair),len(pair))
            if total>0:
                add("Profit margin",100*net/total,f"100 * ({formula}) / SUM({revenue})",list(pair),len(pair),"%")
    if revenue and orders:
        pair=frame[[revenue,orders]].dropna()
        if len(pair):
            add("Average order value",pair[revenue].sum()/pair[orders].nunique(),
                f"SUM({revenue}) / COUNT DISTINCT({orders})",list(pair),len(pair))
    for a,b,label in [("budget","expense expenses actual","Budget remaining"),("revenue income","expenses expense","Net income")]:
        x,y=match(a,measures),match(b,measures)
        if x and y and x!=y:
            pair=frame[[x,y]].dropna()
            if len(pair):
                add(label,(pair[x]-pair[y]).sum(),f"SUM({x}) - SUM({y})",[x,y],len(pair))
    return items


RULES = {
    "decline": dict(objective="Investigate changes",required="Three consecutive complete date buckets with equal observation counts",
                    action="Investigate successive declines",risk="Unmeasured mix and seasonal effects can change totals"),
    "variation": dict(objective="Investigate changes",required="Positive mean with at least three nonnegative date totals",
                      action="Review variability before capacity planning",risk="Historical variation includes seasonality and trend"),
}


def segment_rules(frame,measure,dimension,dates,plan):
    """Evaluate changes at the observed date frequency, with bounded output."""
    cutoff=number(plan.get("variation_percent",30))
    if cutoff is None or not 0<cutoff<=10000:
        raise ValueError("Set a positive variation threshold up to 10000 percent")
    observed=dates.dropna().drop_duplicates().sort_values()
    if len(observed)<3:
        return []
    daily=frame[measure].groupby([frame[dimension],dates],observed=True).agg(["sum","count","size"])
    daily=daily[daily["size"]==daily["count"]]
    actions=[]
    def append(key,label,evidence):
        actions.append(dict(**RULES[key],rule=key,segment=str(label),evidence=evidence))
    periods=observed.iloc[-3:].tolist()
    if periods[2]-periods[1]==periods[1]-periods[0]:
        last=daily[daily.index.get_level_values(1).isin(periods)]
        totals=last["sum"].unstack()
        counts=last["count"].unstack()
        if len(totals.columns)==3:
            eligible=totals[(counts.nunique(axis=1)==1)&totals.diff(axis=1).iloc[:,1:].lt(0).all(axis=1)]
            for label,row in eligible.head(5).iterrows():
                append("decline",label,f"{label} | {measure} totals "+", ".join(f"{d.date()} = {v:,.2f}" for d,v in row.items()))
    summary=daily["sum"].groupby(level=0).agg(["mean","std","size","min"])
    valid=summary[(summary["mean"]>0)&(summary["min"]>=0)&(summary["size"]>=3)]
    cv=100*valid["std"]/valid["mean"]
    for label,v in cv[cv>=cutoff].nlargest(5).items():
        append("variation",label,f"{label} | {measure} sample SD / mean = {v:.1f}% across {valid.loc[label,'size']} dates, review threshold {cutoff:g}%")
    return actions


def explore(frame,p):
    scenarios=p.get("scenarios",[])
    if not isinstance(scenarios,list) or len(scenarios)>8 or any(type(x) not in (float,int) or number(x) is None or abs(x)>1000 for x in scenarios):
        raise ValueError("Choose up to eight finite percentages within +/-1000")
    objective=p.get("objective","Overview")
    if objective not in ("Overview","Concentration","Investigate changes","Quality","Revenue","Expenses"):
        raise ValueError("Unknown objective")
    m=p.get("measure")
    dims=p.get("dimensions",[])
    op=p.get("operation","sum")
    date=p.get("date")
    grain=p.get("grain")
    limit,offset=p.get("limit",10),p.get("offset",0)
    if type(limit)!=int or not 1<=limit<=200 or type(offset)!=int or offset<0:
        raise ValueError("Use a page size of 1 to 200 and a nonnegative offset")
    if not isinstance(dims,list) or len(dims)>2 or any(not isinstance(d,str) or d not in frame for d in dims) or len(set(dims))!=len(dims):
        raise ValueError("Choose up to two distinct grouping columns")
    if not isinstance(m,str) or m not in frame or m in dims or op not in ("sum","mean","median","min","max","std","count","nunique"):
        raise ValueError("Choose a valid measure and aggregation")
    if op not in ("count","nunique") and (kind(frame[m])!="numeric" or (op=="sum" and not additive(m))):
        raise ValueError("Use counts for identifiers and averages for rates")
    focus={"Revenue":{"revenue","sales"},"Expenses":{"expense","expenses","cost","costs"}}
    if objective in focus and (not focus[objective].intersection(words(m)) or op!="sum"):
        raise ValueError("Select a matching additive total for this objective")
    weight=p.get("weight")
    if weight and (not isinstance(weight,str) or weight not in frame or kind(frame[weight])!="numeric" or weight==m or op!="mean"):
        raise ValueError("Choose a separate numeric weight with mean")
    filters=p.get("filters",{})
    if not isinstance(filters,dict) or len(filters)>8:
        raise ValueError("Invalid filter list")
    for c,values in filters.items():
        if c not in frame or not isinstance(values,list) or not 1<=len(values)<=200:
            raise ValueError("Use known filter columns and 1 to 200 exact values")
        frame=frame[frame[c].astype("string").isin([str(v) for v in values])]
    dates=None
    if grain and (not isinstance(grain,str) or date in dims):
        raise ValueError("Use a separate date field for time grouping")
    if date is not None and not isinstance(date,str):
        raise ValueError("Invalid date column")
    if date or grain or p.get("start") or p.get("end"):
        if date not in frame or (not frame.empty and kind(frame[date])!="datetime"):
            raise ValueError("Choose a date column")
        dates=pd.to_datetime(frame[date],errors="coerce")
        mask=dates.notna() if grain else pd.Series(True,index=frame.index)
        if p.get("start"):
            mask &= dates>=pd.Timestamp(p["start"])
        if p.get("end"):
            mask &= dates<pd.Timestamp(p["end"])+pd.Timedelta(days=1)
        frame=frame[mask]
        dates=dates[mask]
    if frame.empty or not frame[m].notna().any():
        raise ValueError("No observed values match these filters")
    groups=[frame[d] for d in dims]
    period=None
    if grain:
        if grain not in ("day","week","month","quarter","year"):
            raise ValueError("Unknown time grouping")
        if grain=="week":
            anchor=dates.min().day_name()[:3].upper() if dates.dt.day_of_week.nunique()==1 else "SUN"
            period=dates.dt.to_period("W-"+anchor).dt.end_time.dt.strftime("%Y-%m-%d")
        else:
            period=dates.dt.to_period(dict(day="D",month="M",quarter="Q",year="Y")[grain]).astype(str)
        groups.insert(0,period)
    s=frame[m]
    grouped=s.groupby(groups,dropna=False,observed=True) if groups else s
    values=grouped.sum(min_count=1) if op=="sum" else grouped.agg(op)
    if weight:
        w=frame[weight].astype(float).where(s.notna())
        if (w<0).any() or w.sum()<=0:
            raise ValueError("Weights must be nonnegative with positive matched total")
        if groups:
            denominator=w.groupby(groups,dropna=False,observed=True).sum()
            values=(s*w).groupby(groups,dropna=False,observed=True).sum()/denominator.where(denominator>0)
        else:
            values=(s*w).sum()/w.sum()
    if not groups:
        values=pd.Series([values],index=["All"])
    values=values.dropna()
    if values.empty:
        raise ValueError("Insufficient observations for this calculation")
    order=p.get("order","time" if grain else "desc")
    if order not in ("time","asc","desc"):
        raise ValueError("Unknown sorting direction")
    if order!="time":
        values=values.sort_values(ascending=order=="asc",kind="stable")
    total=number(s.sum(min_count=1)) if op=="sum" else None
    share=100*values/total if total and total>0 else None
    cumulative=share.cumsum() if share is not None and values.min()>=0 and order=="desc" else None
    threshold=number(p.get("threshold",80))
    if threshold is None or not 0<threshold<=100:
        raise ValueError("Contribution threshold must be above 0 and at most 100")
    rows=[]
    for i,(key,v) in enumerate(values.iloc[offset:offset+limit].items(),offset):
        keys=key if isinstance(key,tuple) else (key,)
        row=dict(group=" / ".join(map(str,keys)),value=number(v),keys=list(map(str,keys)))
        if share is not None:
            row["share_percent"]=number(share.iloc[i])
        if cumulative is not None:
            row["cumulative_percent"]=number(cumulative.iloc[i])
        if grain and not dims and order=="time":
            prev=values.iloc[i-1] if i else None
            row.update(change=number(v-prev) if i else None,
                       growth_percent=number(100*(v-prev)/prev) if i and prev>0 else None,
                       rolling_mean_3=number(values.iloc[i-2:i+1].mean()) if i>=2 else None)
        rows.append(row)
    scope=[str(dates.min()),str(dates.max())] if dates is not None and dates.notna().any() else []
    output=dict(plan=p,rows=rows,groups=len(values),records=len(frame),observed=int(s.count()),period=scope,
                total=total,formula=f"{op.upper()}({m})",source_sha256=frame.attrs.get("digest"),
                chart="line" if grain and not dims and order=="time" else "bar",
                limitations=["Date comparisons use successive observed buckets. Partial buckets and gaps may affect growth.",
                             "Confirm units and additivity before using totals."])
    if scenarios:
        if total is None:
            raise ValueError("Scenario comparison requires an additive total")
        output["scenarios"]=[dict(assumed_percent=x,baseline=total,hypothetical=total*(1+x/100)) for x in scenarios]
    if cumulative is not None:
        output["groups_to_threshold"]=min(len(values),int(cumulative.searchsorted(threshold-1e-9))+1)
    if grain and not dims and len(values)>=4:
        a,b=values.quantile([.25,.75])
        low,high=a-1.5*(b-a),b+1.5*(b-a)
        out=values[(values<low)|(values>high)]
        output["anomalies"]=dict(method="1.5 IQR fences",range=[float(low),float(high)],count=len(out),
            periods=[dict(group=str(k),value=float(v),deviation=float(v-np.clip(v,low,high))) for k,v in out.head(50).items()])
    actions=[]
    if weight:
        output.update(formula=f"SUM({m} * {weight}) / SUM({weight}) on matched rows",observed=int(w.count()))
    if objective in focus and dims and not grain and len(values)>1:
        key=values.idxmax()
        actions.append(dict(action=f"Review the largest {objective.lower()} segment {key} against a comparable period",objective=objective,
            evidence=f"{m} total {values.max():,.2f} across the leading group",risk="Group sizes may differ. Verify coverage before allocating resources."))
    if s.isna().any():
        actions.append(dict(action=f"Check missing {m} values before reporting",objective="Quality",evidence=f"{s.isna().sum()} of {len(s)} rows missing",risk="Missingness may bias comparisons"))
    if cumulative is not None and dims and not grain and len(values)>1:
        actions.append(dict(action=f"Review exposure to {values.index[0]} across {dims[0]}",evidence=f"Leading share {share.iloc[0]:.2f}%. {output['groups_to_threshold']} groups account for at least {threshold:g}%.",objective="Concentration",risk="No exposure tolerance supplied"))
    if output.get("anomalies",{}).get("count"):
        actions.append(dict(action="Compare the flagged periods with surrounding observations",evidence=output["anomalies"],objective="Investigate changes",risk="Seasonality can create legitimate extremes"))
    if objective=="Investigate changes" and len(dims)==1 and dates is not None and op=="sum":
        actions.extend(segment_rules(frame,m,dims[0],dates,p))
    actions.sort(key=lambda x:x["objective"]!=objective)
    for i,a in enumerate(actions,1):
        a.update(priority=i,basis="Historical observations",formula=output["formula"],observations=output["observed"])
    output["recommendations"]=actions
    if objective!="Overview" and not any(a["objective"]==objective for a in actions):
        output["limitations"].append("No matching rule triggered for this objective and grouping.")
    if p.get("records"):
        output["preview"]=frame.iloc[offset:offset+min(limit,50)].astype("string").fillna("").to_dict("records")
    return output
