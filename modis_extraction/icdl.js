// FINAL CORN YIELD MODIS EXPORTER — 2021–2025.
// Open in Notepad and paste the ENTIRE file into code.earthengine.google.com.
// Same completed MODIS periods, QA, indices, reducer/grid and mask gates as V4.
// Default: 27 monthly model CSVs + 5 temporal audits + 1 asset audit = 33 tasks.
// 2021: published only. 2022–2025: OUR + published. No OUR 2021 is invented.
// Set YEARS to a subset when re-extracting only one year.
// Existing annual same-year training histories and evaluation-year previous
// CDL controls can be reused if their timing/units match this exporter.
// Optional annual exports below add final-CDL/hindsight and previous-CDL/control
// CSVs for the evaluation years; HISTORY_YEARS adds SAME-YEAR history only.
// There is NO historical previous-CDL training experiment in the final model.
// Re-extracting mask features never trains an ICDL classifier.
// Month-end mask dates and zero MODIS release lag are documented assumptions,
// not an independent reconstruction of original historical publication dates.
// Counts are 250 m analysis samples, NOT corn area or native 10/30 m counts.
// Missing vegetation remains blank; missing sample counts are zero.

// Confirm the 2023 asset names and spatial coverage before using these results.
var YEARS = [2021, 2022, 2023, 2024, 2025];
var EXPORT_ANNUAL_CDL = false;  // true to regenerate evaluation-year CDL CSVs
var HISTORY_YEARS = [];       // e.g. [2008,2009,...,2020], SAME-YEAR only
var MONTHS = ['June', 'July', 'August'];
var ASSET_ROOT = 'projects/YOUR_PROJECT/assets/';
var DRIVE_FOLDER = 'CornYield_FINAL_MODIS_2021_2025';
var SOURCES_BY_YEAR = {
  2021: ['STUDY'],
  2022: ['CLEAN_REBUILT', 'STUDY'],
  2023: ['CLEAN_REBUILT', 'STUDY'],
  2024: ['CLEAN_REBUILT', 'STUDY'],
  2025: ['CLEAN_REBUILT', 'STUDY']
};

var OUR_ASSETS = {
  2022: {
    June: [ASSET_ROOT + 'OurJune2022_CornBelt_CornMask30m_CLEAN_REBUILT'],
    July: [ASSET_ROOT + 'OurJuly2022_CornBelt_CornMask30m_CLEAN_REBUILT'],
    August: [ASSET_ROOT + 'OurAugust2022_CornBelt_CornMask30m_CLEAN_REBUILT']
  },
  2023: {
    June: [ASSET_ROOT + 'OurJune2023_CornBelt_CornMask30m'],
    July: [ASSET_ROOT + 'OurJuly2023_CornBelt_CornMask30m'],
    August: [ASSET_ROOT + 'OurAUG2023_CornBelt_CornMask30m']
  },
  2024: {
    June: [ASSET_ROOT + 'OurJune2024_CornBelt_CornMask30m_CLEAN_REBUILT'],
    July: [ASSET_ROOT + 'OurJuly2024_CornBelt_CornMask30m_CLEAN_REBUILT'],
    August: [ASSET_ROOT + 'OurAugust2024_CornBelt_CornMask30m_CLEAN_REBUILT']
  },
  2025: {
    June: [ASSET_ROOT + 'OurJune2025_CornBelt_CornMask30m_CLEAN_REBUILT'],
    July: [ASSET_ROOT + 'OurJuly2025_CornBelt_CornMask30m_CLEAN_REBUILT'],
    August: [ASSET_ROOT + 'OurAugust2025_CornBelt_CornMask30m_CLEAN_REBUILT']
  }
};

// Exact documented sources; no alternative asset names are guessed.
// IMPORTANT: 2022 retains the archived published 10 m source from V4.
// 2023 uses the separate CropSmart 30 m source from the 2023 comparison.
// 2021/2024/2025 use the newly ingested CropMap30m assets.
// Thus STUDY is a scenario label, not proof of one product/resolution in all years.
// For a different 2022 product, explicitly replace its IDs and product label.
var PUBLISHED_ASSETS = {
  2021: {
    June: [ASSET_ROOT + '2021JuneCropMap30m'],
    July: [ASSET_ROOT + '2021JulyCropMap30m'],
    August: [ASSET_ROOT + '2021AugustCropMap30m']
  },
  2022: {
    June: [ASSET_ROOT + 'Inseason2022June10m_tile_01_NW',
           ASSET_ROOT + 'Inseason2022June10m_tile_02_NE',
           ASSET_ROOT + 'Inseason2022June10m_tile_03_SW',
           ASSET_ROOT + 'Inseason2022June10m_tile_04_SE'],
    July: [ASSET_ROOT + 'Inseason2022July10m_tile_01_NW'],
    August: [ASSET_ROOT + 'Inseason2022Aug10m_tile_01_NW']
  },
  2023: {
    June: [ASSET_ROOT + 'CornBelt2023_June_CropSmart30m'],
    July: [ASSET_ROOT + 'CornBelt2023_July_CropSmart30m'],
    August: [ASSET_ROOT + 'CornBelt2023_August_CropSmart30m']
  },
  2024: {
    June: [ASSET_ROOT + '2024JuneCropMap30m'],
    July: [ASSET_ROOT + '2024JulyCropMap30m'],
    August: [ASSET_ROOT + '2024AugustCropMap30m']
  },
  2025: {
    June: [ASSET_ROOT + '2025JuneCropMap30m'],
    July: [ASSET_ROOT + '2025JulyCropMap30m'],
    August: [ASSET_ROOT + '2025AugustCropMap30m']
  }
};
var PUBLISHED_PRODUCT_BY_YEAR = {
  2021:'CROPSMART_30M', 2022:'PUBLISHED_ARCHIVED_10M',
  2023:'CROPSMART_30M', 2024:'CROPSMART_30M', 2025:'CROPSMART_30M'
};
var OUR_CORN_CODE = 1;
var PUBLISHED_CORN_CODE = 1; // same assumption as the prior published-map runs
// Optional later availability, e.g. {'STUDY_2024_June':'2024-07-15'}.
var MASK_AVAILABLE_ON = {};

function prepareRuns() {
  if (ASSET_ROOT.indexOf('YOUR_PROJECT') >= 0) {
    throw new Error('Set ASSET_ROOT and verify all monthly asset IDs before export.');
  }
  var runs = [];
  var names = {};
  function add(run) {
    if (names[run.name]) throw new Error('Duplicate output name: ' + run.name);
    if (!run.ids.length || run.ids.some(function(id) {
      return typeof id !== 'string' || !id.length;
    })) throw new Error('Invalid asset configuration: ' + run.name);
    names[run.name] = true;
    runs.push(run);
  }
  YEARS.forEach(function(year) {
    if ([2021,2022,2023,2024,2025].indexOf(year) < 0) {
      throw new Error('Unsupported evaluation year: ' + year);
    }
    MONTHS.forEach(function(month,i) {
      var defaultAfter = year + (i === 0 ? '-07-01' : i === 1 ? '-08-01' : '-09-01');
      SOURCES_BY_YEAR[year].forEach(function(family) {
        var label = family + '_' + year + '_' + month;
        var after = MASK_AVAILABLE_ON[label] || defaultAfter;
        if (!/^\d{4}-\d{2}-\d{2}$/.test(after) || after < defaultAfter) {
          throw new Error('Invalid availability for ' + label);
        }
        var ours = family === 'CLEAN_REBUILT';
        var ids = (ours ? OUR_ASSETS : PUBLISHED_ASSETS)[year][month];
        add({year:year, maskYear:year, month:month, family:family, ids:ids,
          cornCode:ours ? OUR_CORN_CODE : PUBLISHED_CORN_CODE,
          nodata:ours || year === 2022 ? [255] : [0,255],
          band:0, after:after,
          product:ours ? 'OUR_CLEAN_REBUILT_30M' : PUBLISHED_PRODUCT_BY_YEAR[year],
          availabilityBasis:'ASSUMED_MONTH_END_AND_COMPLETED_MODIS',
          name:'Corn_MODIS_' + year + '_' + family + '_' + month.toUpperCase()});
      });
    });
  });
  function addAnnual(year, previous) {
    var maskYear = year - (previous ? 1 : 0);
    add({year:year, maskYear:maskYear, month:'',
      family:previous ? 'PREVIOUS_CDL' : 'FINAL_CDL',
      ids:['USDA/NASS/CDL/' + maskYear], band:'cropland',
      cornCode:1, nodata:[0,255], after:year + '-01-01',
      product:'USDA_NASS_CDL',
      availabilityBasis:previous ? 'ASSUMED_JAN1_PREVIOUS_YEAR_CDL' : 'HINDSIGHT_FINAL_CDL',
      name:previous ? 'Corn_MODIS_' + year + '_PREVIOUS_CDL' : 'Corn_MODIS_same_year_' + year});
  }
  if (EXPORT_ANNUAL_CDL) {
    YEARS.forEach(function(year) { addAnnual(year,false); addAnnual(year,true); });
  }
  HISTORY_YEARS.forEach(function(year) {
    if (year % 1 !== 0 || year < 2008 || year >= Math.min.apply(null,YEARS)) {
      throw new Error('HISTORY_YEARS must be 2008 or later and before the first evaluation year.');
    }
    addAnnual(year,false);
  });
  return runs;
}
function cornMaskFromRun(run) {
  var images = run.ids.map(function(id) {
    var classification = ee.Image(id).select([run.band], ['classification']);
    run.nodata.forEach(function(value) {
      classification = classification.updateMask(classification.neq(value));
    });
    return classification;
  });
  var classes = images.length === 1 ? images[0] : ee.ImageCollection(images).mosaic();
  return classes.eq(run.cornCode).selfMask();
}

// COMPLETED-PERIOD POLICY, version CY2_COMPLETED_MODIS_V1.
// Forecast date is end of the labeled day UTC (exclusive next-midnight boundary).
// Default lag=0 guarantees observation-period causality, NOT actual publication
// availability. Set a documented lag for a sensitivity run; do not claim a fixed
// lag reproduces historical GEE ingestion or original product versions.
var MODIS_RELEASE_LAG_DAYS = 0;
var DOYS = [65,81,97,113,129,145,161,177,193,209,225,241,257,273];
var REDUCE_SCALE = 250;
var TILE_SCALE = 8;
var STATE_FIPS = ['19','17','18','31','27','29','20','46','38','39','55','26'];
var VEG = ['NDVI','EVI_scaled','EVI2','NDMI','NDWI','NIRv','GCI'];
var COUNTS = VEG.map(function(b) { return b + '_count'; });
var AUDIT_FIELDS = ['temporal_policy','forecast_doy','forecast_end_exclusive',
  'assumed_release_lag_days','period_start','period_end_exclusive',
  'latest_observation_date','mod13_period_count','mod09_period_count',
  'complete_periods_present','mask_available_after','mask_eligible_at_row_date',
  'feature_available_on','row_temporally_eligible','availability_basis'];
var COUNTIES = ee.FeatureCollection('TIGER/2018/Counties')
  .filter(ee.Filter.inList('STATEFP', STATE_FIPS));
var MOD13_RAW = ee.ImageCollection('MODIS/061/MOD13Q1');
var MOD09_RAW = ee.ImageCollection('MODIS/061/MOD09A1');
var ANALYSIS_CRS = ee.Image(MOD13_RAW.first()).select('NDVI').projection();
if (MODIS_RELEASE_LAG_DAYS < 0 || MODIS_RELEASE_LAG_DAYS % 1 !== 0) {
  throw new Error('MODIS_RELEASE_LAG_DAYS must be a nonnegative integer.');
}

// Periods restart on January 1; the last one may be shorter than 8/16 days.
function tagPeriod(image, days) {
  var start = ee.Date(image.get('system:time_start'));
  var nextYear = ee.Date.fromYMD(ee.Number(start.get('year')).add(1), 1, 1);
  var end = ee.Date(ee.Number(start.advance(days, 'day').millis())
    .min(nextYear.millis()));
  return image.set('period_end_ms', end.millis())
    .set('assumed_available_ms', end.advance(MODIS_RELEASE_LAG_DAYS, 'day').millis());
}
var MOD13 = MOD13_RAW.map(function(i) { return tagPeriod(i, 16); });
var MOD09 = MOD09_RAW.map(function(i) { return tagPeriod(i, 8); });

// Masked fallbacks retain bands if upstream data are missing. No zeros fabricated.
function emptyBands(names) {
  return ee.Image.constant(names.map(function() { return 0; }))
    .rename(names).updateMask(ee.Image.constant(0));
}
function forecastDate(year, doy) {
  return ee.Date.fromYMD(year, 1, 1).advance(doy - 1, 'day');
}
function buildComposite(year, doy) {
  var date = forecastDate(year, doy);
  var cutoff = date.advance(1, 'day');
  var ready = MOD13.filterDate(date.advance(-64, 'day'), cutoff)
    .filter(ee.Filter.lte('assumed_available_ms', cutoff.millis()))
    .sort('system:time_start', false).limit(1);
  var n13 = ready.size();
  var dummy = emptyBands(['NDVI','EVI','SummaryQA'])
    .set('system:time_start', date.advance(-32, 'day').millis())
    .set('period_end_ms', date.advance(-16, 'day').millis());
  var selected = ee.Image(ee.Algorithms.If(n13.gt(0), ready.first(), dummy));
  var start = ee.Date(selected.get('system:time_start'));
  var end = ee.Date(selected.get('period_end_ms'));
  // Both products cover the SAME completed period. Usually one MOD13 + two MOD09.
  var ready09 = MOD09.filterDate(start, end)
    .filter(ee.Filter.lte('period_end_ms', end.millis()))
    .filter(ee.Filter.lte('assumed_available_ms', cutoff.millis()));
  var n09 = ready09.size();
  var vi = ee.Image(prepMOD13(selected));
  var sr = ee.Image(ee.Algorithms.If(n09.gt(0), ready09.map(prepMOD09).median(),
    emptyBands(['RED','NIR','GREEN','SWIR1','EVI2','NDMI','NDWI','GCI'])));
  // Do not silently average an incomplete set of source periods.
  var expected09 = end.difference(start, 'day').divide(8).ceil();
  var complete = n13.eq(1).and(n09.eq(expected09));
  var nirv = sr.select('NIR').multiply(vi.select('NDVI')).rename('NIRv');
  var result = vi.addBands(sr.select(['EVI2','NDMI','NDWI','GCI']))
    .addBands(nirv).select(VEG).updateMask(ee.Image.constant(complete));
  return result.set({
    temporal_policy: 'CY2_COMPLETED_MODIS_V1', forecast_doy: doy,
    forecast_end_exclusive: cutoff.format('YYYY-MM-dd'),
    assumed_release_lag_days: MODIS_RELEASE_LAG_DAYS,
    period_start: ee.Algorithms.If(n13.gt(0), start.format('YYYY-MM-dd'), 'MISSING'),
    period_end_exclusive: ee.Algorithms.If(n13.gt(0), end.format('YYYY-MM-dd'), 'MISSING'),
    latest_observation_date: ee.Algorithms.If(n13.gt(0), end.advance(-1,'day').format('YYYY-MM-dd'), 'MISSING'),
    mod13_period_count: n13, mod09_period_count: n09,
    complete_periods_present: complete,
    source_available_ms: end.advance(MODIS_RELEASE_LAG_DAYS, 'day').millis()
  });
}
// Build a CSV row without passing nullable reducer results to Dictionary.set.
// Dictionary.map drops keys whose value is null; selectors retain blank CSV cells.
function countyExportFeature(f, date, year, properties) {
  f = ee.Feature(f);
  var meanNames = VEG.map(function(b) { return b + '_mean'; });
  var means = f.toDictionary().select(meanNames, true)
    .map(function(key, value) { return value; });
  // Rename only keys actually present: missing means remain missing, never zero.
  var present = means.keys();
  var renamed = present.map(function(key) {
    return ee.String(key).replace('_mean$', '');
  });
  means = means.rename(present, renamed);
  var counts = ee.Dictionary.fromLists(COUNTS, COUNTS.map(function(key) {
    var value = f.get(key);
    return ee.Algorithms.If(ee.Algorithms.IsEqual(value, null), 0, value);
  }));
  var metadata = ee.Dictionary({
    GEOID: f.get('GEOID'), date: date.format('YYYY-MM-dd'), year: year
  });
  return ee.Feature(null, metadata.combine(means).combine(counts).combine(properties));
}

function reduceCheckpoint(year, doy, cornMask, maskAfter) {
  var date = forecastDate(year, doy);
  var vegetation = buildComposite(year, doy);
  // Historical vegetation can be re-extracted with a later-available monthly mask.
  // Such early rows are history for later predictions, NOT early forecasts.
  var available = ee.Date(maskAfter);
  var eligible = date.millis().gte(available.millis());
  var complete = ee.Number(vegetation.get('complete_periods_present'));
  var featureReady = ee.Date(available.millis().max(
    ee.Number(vegetation.get('source_available_ms'))));
  var usable = eligible.and(complete).and(featureReady.millis()
    .lte(date.advance(1, 'day').millis()));
  var properties = vegetation.toDictionary(AUDIT_FIELDS.slice(0,10))
    .set('mask_available_after', maskAfter)
    .set('mask_eligible_at_row_date', eligible)
    .set('feature_available_on', ee.Algorithms.If(complete,
      featureReady.format('YYYY-MM-dd'), 'MISSING_DATA'))
    .set('row_temporally_eligible', usable)
    .set('availability_basis', 'ASSUMED_MONTH_END_AND_COMPLETED_MODIS');
  var reduced = vegetation.updateMask(cornMask).reduceRegions({
    collection: COUNTIES,
    reducer: ee.Reducer.mean().combine({reducer2: ee.Reducer.count(), sharedInputs:true}),
    crs: ANALYSIS_CRS, scale: REDUCE_SCALE, tileScale: TILE_SCALE
  });
  return reduced.map(function(f) {
    return countyExportFeature(f, date, year, properties);
  });
}
function exportMaskedYear(year, cornMask, name, maskAfter, run) {
  var rows = ee.FeatureCollection([]);
  DOYS.forEach(function(d) { rows = rows.merge(reduceCheckpoint(year,d,cornMask,maskAfter)); });
  rows = rows.map(function(f) {
    return f.set({mask_family:run.family, mask_month:run.month,
      mask_asset_ids:run.ids.join('|'), mask_corn_code:run.cornCode,
      mask_product:run.product, mask_year:run.maskYear, availability_basis:run.availabilityBasis});
  });
  Export.table.toDrive({collection:rows, description:name+'_COMPLETED',
    folder:DRIVE_FOLDER,fileNamePrefix:name,fileFormat:'CSV',
    selectors:['GEOID','date','year'].concat(VEG,COUNTS,AUDIT_FIELDS,
      ['mask_family','mask_month','mask_asset_ids','mask_corn_code','mask_product','mask_year'])});
}
function exportTemporalAudit(year) {
  var rows = ee.FeatureCollection(DOYS.map(function(d) {
    var v = buildComposite(year,d);
    return ee.Feature(null,v.toDictionary(AUDIT_FIELDS.slice(0,10)).set('year',year));
  }));
  print('Check all complete_periods_present values are true:', year, rows);
  Export.table.toDrive({collection:rows,description:'TemporalAudit_MODIS_'+year,
    folder:DRIVE_FOLDER,fileNamePrefix:'TemporalAudit_MODIS_'+year,fileFormat:'CSV'});
}

// QA and index definitions retained from the attached exporter.
function prepMOD13(image) {
  var good = image.select('SummaryQA').lte(1);
  var ndvi = image.select('NDVI').multiply(0.0001).rename('NDVI');
  var evi = image.select('EVI').multiply(0.0001).rename('EVI_scaled');
  // copyProperties returns Element; restore the Image type explicitly.
  return ee.Image(ndvi.addBands(evi).updateMask(good)
    .copyProperties(image, ['system:time_start']));
}
function prepMOD09(image) {
  var qa = image.select('StateQA');
  var cloud = qa.bitwiseAnd(3);
  var good = cloud.eq(0).or(cloud.eq(3))
    .and(qa.rightShift(2).bitwiseAnd(1).eq(0))
    .and(qa.rightShift(10).bitwiseAnd(1).eq(0))
    .and(qa.rightShift(12).bitwiseAnd(1).eq(0));
  var sr = image.select(['sur_refl_b01','sur_refl_b02',
    'sur_refl_b04','sur_refl_b06']).multiply(0.0001)
    .rename(['RED','NIR','GREEN','SWIR1']);
  var red = sr.select('RED');
  var nir = sr.select('NIR');
  var green = sr.select('GREEN');
  var swir = sr.select('SWIR1');
  var valid = red.gt(0).and(red.lte(1))
    .and(nir.gt(0)).and(nir.lte(1))
    .and(green.gt(0)).and(green.lte(1))
    .and(swir.gt(0)).and(swir.lte(1));
  var evi2 = nir.subtract(red).multiply(2.5)
    .divide(nir.add(red.multiply(2.4)).add(1)).rename('EVI2');
  var ndmi = nir.subtract(swir).divide(nir.add(swir)).rename('NDMI');
  var ndwi = green.subtract(nir).divide(green.add(nir)).rename('NDWI');
  var gci = nir.divide(green).subtract(1).rename('GCI');
  // Keep mapped reflectance results typed as images as well.
  return ee.Image(sr.addBands(evi2).addBands(ndmi).addBands(ndwi).addBands(gci)
    .updateMask(good).updateMask(valid)
    .copyProperties(image, ['system:time_start']));
}

// Validate actual image access instead of relying on metadata.type spelling.
// Sequential requests also avoid flooding a project in restricted mode.
// No export tasks are created until EVERY selected image has passed.
function validateAssetsThenRun(runs, onReady) {
  var ids = [];
  var seen = {};
  runs.forEach(function(run) {
    run.ids.forEach(function(id) {
      if (!seen[id]) { seen[id] = true; ids.push(id); }
    });
  });
  function next(index) {
    if (index === ids.length) {
      print('Image access verified:', ids.length, 'assets. Creating export tasks.');
      onReady(runs);
      return;
    }
    var id = ids[index];
    function fail(message) {
      print('IMAGE ACCESS CHECK FAILED — no export tasks created.');
      print('Asset:', id);
      print('Earth Engine error:', String(message));
    }
    try {
      ee.Image(id).bandNames().evaluate(function(bands, error) {
        if (error) { fail(error); return; }
        if (!Array.isArray(bands) || bands.length === 0) {
          fail('No image bands were returned.');
          return;
        }
        print('Image OK (' + (index + 1) + '/' + ids.length + ')', id, bands);
        next(index + 1);
      });
    } catch (error) { fail(error); }
  }
  next(0);
}
function exportAssetAudit(runs) {
  var features = [];
  runs.forEach(function(run) {
    run.ids.forEach(function(id) {
      var image = ee.Image(id);
      var projection = image.select([run.band]).projection();
      features.push(ee.Feature(null, {
        observation_year:run.year, source_mask_year:run.maskYear,
        source_family:run.family, source_month:run.month,
        source_product:run.product, asset_id:id,
        band_names:image.bandNames().join('|'),
        native_crs:projection.crs(), native_nominal_scale_m:projection.nominalScale(),
        analysis_scale_m:REDUCE_SCALE, corn_code:run.cornCode,
        excluded_codes:run.nodata.join('|'), assumed_available_after:run.after,
        availability_basis:run.availabilityBasis,
        note:'Asset ID/product label does not independently establish source provenance or original release date.'
      }));
    });
  });
  var rows = ee.FeatureCollection(features);
  print('Source/grid audit — check each year/product:', rows);
  Export.table.toDrive({collection:rows, description:'AssetAudit_FINAL_MODIS',
    folder:DRIVE_FOLDER, fileNamePrefix:'AssetAudit_FINAL_MODIS', fileFormat:'CSV'});
}
function createExportTasks(runs) {
  runs.forEach(function(run) {
    print(run.name, run.product, run.ids);
    exportMaskedYear(run.year, cornMaskFromRun(run), run.name, run.after, run);
  });
  var auditYears = [];
  runs.forEach(function(run) {
    if (auditYears.indexOf(run.year) < 0) auditYears.push(run.year);
  });
  auditYears.forEach(exportTemporalAudit);
  exportAssetAudit(runs);
  print(runs.length + ' model CSVs + ' + auditYears.length + ' temporal audits + 1 asset audit.');
  print('Start the tasks manually. Output Drive folder:', DRIVE_FOLDER);
  print('CLEAN_REBUILT = OUR; STUDY = PUBLISHED; PREVIOUS_CDL = inference control.');
  print('2022 STUDY is archived 10 m; 2023 STUDY uses the separate CropSmart 30 m assets.');
  print('Keep product labels and exact asset IDs when archiving results.');
  print('Replace superseded CSVs with the same scenario/year/month; conflicting versions stop Python.');
}
var RUNS = prepareRuns();
print('Final MODIS extraction: completed periods; existing QA/indices/grid retained.');
print('Checking all selected image assets before creating export tasks.');
validateAssetsThenRun(RUNS, createExportTasks);
