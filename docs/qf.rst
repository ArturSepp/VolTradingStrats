Synthetic inverse option study
==============================

Author `Artur Sepp <https://github.com/ArturSepp>`_ · :download:`Repository guide <../README.md>` · :download:`CITATION.cff <../CITATION.cff>`

This exercise demonstrates the accounting and reporting conventions associated with `Lucic and Sepp (2024) <https://doi.org/10.1080/14697688.2024.2364804>`_ in Quantitative Finance. The strategy uses predetermined at-the-money pairs.

.. code-block:: console

   $ python -m papers.inverse_options_qf_2023.replication.run --fixture --output synthetic-output
   $ python -m papers.inverse_options_qf_2023.replication.run --reference --output synthetic-output

The first command creates the model, fills, 10,081 hourly observations and 60 rolls. QuantInvestStrats (QIS) reports two rows of statistics. The zero-rate Sharpe here divides annualised compound growth by daily log volatility scaled by the square root of 365.

The second command checks 18 rounded values against the same generated sample at full precision. Its two CSVs share a single synthetic origin. No historical comparison, licensed market observations, article tables or independent empirical replication are included.
