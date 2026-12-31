# Channel analytics from Studio exports

`production.analytics` keeps a history of exports you download by hand. It never connects to
YouTube. Data lives in `analytics.sqlite` in the private workspace, separate from the ledger.

## Import

In Studio analytics open Advanced mode, choose the Content tab and a date range, and export
as CSV. Unzip it and import `Table data.csv`. The file does not say which dates it covers or
when you downloaded it, so you must.

```bash
python -m production.analytics --channel main import "Table data.csv" \
  --start 2026-01-01 --end 2026-01-31 --collected 2026-02-03
python -m production.analytics --channel main categorize categories.csv
python -m production.analytics --channel main retention curve.csv --video VIDEO_ID \
  --collected 2026-02-03
python -m production.analytics --channel main report
python -m production.analytics --channel main report --video VIDEO_ID
```

`categories.csv` has the columns `video,category,format`. Format is optional and is `short`,
`long` or `live`. The tool never guesses it. Retention files use the same rules as
[yt-retention](../skills/yt-retention/SKILL.md).

- The same file as the previous collection is skipped, even when renamed. The same file for
  different dates, or different data for the same dates and collection day, is refused.
- A later collection of the same period replaces the earlier one in reports. Both are stored.
- One bad row rejects the whole file and nothing is saved.
- Unknown columns are listed in the result. English headers only.
- Studio limits an export to 500 rows. A file that long is marked `possibly_truncated`.

## Reports

|Section|How it is calculated|
|---|---|
|periods|Channel totals come from the export's Total row. Without one, views and other counts are summed. If a video has no value or the file reached 500 rows the sum is marked `partial_sum` and is not compared. Click-through rate and averages are left empty, because adding ratios gives a wrong number.|
|unlisted_views|Channel total minus listed videos|
|changes|Absolute changes only between periods of equal length that do not overlap. Otherwise a daily rate, or a reason.|
|comparisons|Views against the median of the same format in the last period|
|categories|Video counts and median views|
|publishing|Videos per month, median and longest gap|
|retention|Share watching at 30 seconds, halfway and the end, in publication order. The end is empty when the curve stops before 95% of the video.|

Missing values are null and never zero. Views in a period favor videos that were live for all
of it. Results describe what happened and do not show why.

## Grafana later

```bash
python -m production.analytics --channel main export --format csv > metrics.csv
```

Each row holds one known value: `time,channel,scope,video,title,category,format,metric,value,
period_start,period_end`. Time is the end of the period. The same rows are available as the SQL
view `metric_points`, for a SQLite data source or a later PostgreSQL copy. Text starting with a
formula character gets a leading apostrophe in CSV. Use `--format jsonl` for exact text. No
Grafana service was installed or tested.

## Limits

Column names were taken from public descriptions of the export and tested with invented files.
No real export was available, so check `ignored_columns` on the first import. Daily exports by
date and other languages are not supported yet.
