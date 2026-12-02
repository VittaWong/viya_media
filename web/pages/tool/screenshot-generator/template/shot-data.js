(function (global) {
  'use strict';

  function money(value) {
    return Number(value).toFixed(2);
  }

  function rate(current, previous) {
    if (!previous) return '0.00%';
    var value = ((current - previous) / previous) * 100;
    return (value > 0 ? '+' : '') + value.toFixed(2) + '%';
  }

  function ecpm(income, exposure) {
    if (!exposure) return '0.00';
    return money((income / exposure) * 1000).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }

  // 固定数据：[日期, 封面曝光, 封面收入, 原生曝光, 原生收入, 激励曝光, 激励收入]
  // 激励广告占 65%，原生模板广告占 20%，封面广告占 15%
  var FIXED_ROWS = [
    ['2026-10-01', 139, 2.09, 112, 2.79, 91, 9.06],
    ['2026-10-02', 177, 2.65, 142, 3.54, 115, 11.50],
    ['2026-10-03', 128, 1.92, 102, 2.56, 83, 8.30],
    ['2026-10-04', 221, 3.31, 176, 4.41, 143, 14.32],
    ['2026-10-05', 157, 2.35, 125, 3.13, 102, 10.18],
    ['2026-10-06', 252, 3.78, 202, 5.05, 164, 16.40],
    ['2026-10-07', 204, 3.06, 163, 4.07, 132, 13.24],
    ['2026-10-08', 117, 1.76, 94, 2.35, 76, 7.65],
    ['2026-10-09', 241, 3.61, 192, 4.81, 156, 15.65],
    ['2026-10-10', 164, 2.46, 131, 3.28, 106, 10.65],
    ['2026-10-11', 283, 4.25, 227, 5.67, 184, 18.44],
    ['2026-10-12', 149, 2.23, 119, 2.97, 96, 9.64],
    ['2026-10-13', 197, 2.95, 158, 3.94, 128, 12.81],
    ['2026-10-14', 111, 1.66, 89, 2.22, 72, 7.20],
    ['2026-10-15', 231, 3.46, 184, 4.61, 150, 14.98],
    ['2026-10-16', 181, 2.72, 145, 3.62, 118, 11.77],
    ['2026-10-17', 131, 1.97, 105, 2.62, 85, 8.53],
    ['2026-10-18', 269, 4.04, 215, 5.38, 175, 17.50],
    ['2026-10-19', 212, 3.18, 170, 4.24, 138, 13.77],
    ['2026-10-20', 142, 2.13, 114, 2.84, 92, 9.22],
    ['2026-10-21', 245, 3.67, 196, 4.89, 159, 15.88],
    ['2026-10-22', 174, 2.61, 139, 3.48, 113, 11.32],
    ['2026-10-23', 122, 1.83, 98, 2.44, 79, 7.92],
    ['2026-10-24', 261, 3.92, 209, 5.22, 170, 16.96],
    ['2026-10-25', 193, 2.89, 154, 3.85, 125, 12.53],
    ['2026-10-26', 155, 2.32, 124, 3.09, 100, 10.05],
    ['2026-10-27', 297, 4.45, 237, 5.93, 193, 19.28],
    ['2026-10-28', 208, 3.12, 166, 4.15, 135, 13.50],
    ['2026-10-29', 137, 2.05, 109, 2.73, 89, 8.87],
    ['2026-10-30', 249, 3.73, 199, 4.98, 162, 16.18],
    ['2026-10-31', 187, 2.81, 150, 3.75, 122, 12.20],
    ['2026-11-01', 169, 2.53, 135, 3.37, 109, 10.94],
    ['2026-11-02', 121, 1.81, 96, 2.41, 78, 7.85],
    ['2026-11-03', 235, 3.53, 188, 4.70, 153, 15.28],
    ['2026-11-04', 202, 3.03, 162, 4.04, 131, 13.13],
    ['2026-11-05', 150, 2.25, 120, 3.00, 97, 9.73],
    ['2026-11-06', 272, 4.08, 218, 5.44, 177, 17.68],
    ['2026-11-07', 184, 2.76, 147, 3.68, 120, 11.96],
    ['2026-11-08', 129, 1.93, 103, 2.57, 84, 8.36],
    ['2026-11-09', 289, 4.34, 232, 5.79, 188, 18.80],
    ['2026-11-10', 195, 2.93, 156, 3.91, 127, 12.71],
    ['2026-11-11', 115, 1.72, 92, 2.30, 75, 7.46],
    ['2026-11-12', 246, 3.69, 197, 4.92, 160, 15.97],
    ['2026-11-13', 177, 2.65, 141, 3.53, 114, 11.45],
    ['2026-11-14', 108, 1.62, 87, 2.17, 70, 7.04],
    ['2026-11-15', 265, 3.97, 212, 5.29, 172, 17.18],
    ['2026-11-16', 214, 3.21, 171, 4.28, 139, 13.90],
    ['2026-11-17', 145, 2.18, 116, 2.91, 95, 9.47],
    ['2026-11-18', 300, 4.50, 240, 6.00, 195, 19.50],
    ['2026-11-19', 224, 3.36, 179, 4.48, 146, 14.57],
    ['2026-11-20', 160, 2.40, 128, 3.20, 104, 10.40],
    ['2026-11-21', 185, 2.77, 148, 3.70, 120, 12.02],
    ['2026-11-22', 136, 2.04, 109, 2.72, 89, 8.86],
    ['2026-11-23', 100, 1.50, 80, 2.00, 65, 6.50],
    ['2026-11-24', 175, 2.62, 140, 3.50, 114, 11.37],
    ['2026-11-25', 151, 2.27, 121, 3.03, 98, 9.84],
    ['2026-11-26', 124, 1.86, 99, 2.48, 81, 8.07],
    ['2026-11-27', 200, 3.00, 160, 4.00, 130, 12.98]
  ];

  var coverRows = [];
  var nativeRows = [];
  var incentiveRows = [];
  var dailyIncome = [];

  FIXED_ROWS.forEach(function (row) {
    coverRows.push({ date: row[0], exposure: row[1], income: row[2] });
    nativeRows.push({ date: row[0], exposure: row[3], income: row[4] });
    incentiveRows.push({ date: row[0], exposure: row[5], income: row[6] });
    dailyIncome.push({ date: row[0], income: Number(money(row[2] + row[4] + row[6])) });
  });

  function viewRows(rows) {
    return rows.map(function (row) {
      return {
        date: row.date,
        exposure: String(row.exposure),
        income: money(row.income),
        ecpm: ecpm(row.income, row.exposure)
      };
    }).reverse();
  }

  function incomeAt(index) {
    return dailyIncome[index] ? dailyIncome[index].income : 0;
  }

  var last = dailyIncome.length - 1;
  var monthPrefix = FIXED_ROWS[last][0].slice(0, 7);
  var monthIncome = dailyIncome.reduce(function (sum, item) {
    return item.date.slice(0, 7) === monthPrefix ? sum + item.income : sum;
  }, 0);

  global.ShotMockData = {
    account: '生命时间计算器',
    title: '指标数据明细',
    rangeLabel: '近7日',
    metricLabel: '组合指标',
    statusBar: {
      time: '12:08',
      battery: 86,
      signal: '5G'
    },
    startDate: FIXED_ROWS[0][0],
    endDate: FIXED_ROWS[last][0],
    dailyIncome: dailyIncome,
    summary: {
      yesterdayIncome: money(incomeAt(last)),
      dayOverDay: rate(incomeAt(last), incomeAt(last - 1)),
      weekOverWeek: rate(incomeAt(last), incomeAt(last - 7)),
      monthIncome: money(monthIncome)
    },
    columns: [
      { key: 'date', label: '日期', cls: 'mock-col-date' },
      { key: 'exposure', label: '曝光量', cls: 'mock-col-exp' },
      { key: 'income', label: '收入', cls: 'mock-col-income' },
      { key: 'ecpm', label: 'eCPM', cls: 'mock-col-ecpm' }
    ],
    adTypes: {
      cover: { label: '封面广告', rows: viewRows(coverRows) },
      native: { label: '原生模板广告', rows: viewRows(nativeRows) },
      incentive: { label: '激励式广告', rows: viewRows(incentiveRows) }
    }
  };
})(window);
