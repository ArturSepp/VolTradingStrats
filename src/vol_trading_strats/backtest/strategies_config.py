"""
configureation of strategy rolls
"""
from __future__ import annotations  # to allow class method annotations

from enum import Enum
from typing import NamedTuple, Tuple, Optional

from option_chain_analytics import NearestStrikeOnGrid, StrikeSelection
from option_chain_analytics.utils.roll_maturities import RollMaturitySelection


MATURITY_SELECTION = RollMaturitySelection.WEEKLY_FRIDAY  # WEEKLY_FRIDAY, MONTHLY_LAST_FRIDAY, QUARTERLY_LAST_FRIDAY
NEAREST_STRIKE_ON_GRID = NearestStrikeOnGrid.NEAREST


class GenericOptionStrategy(NamedTuple):
    name: str = 'ShortStraddle'
    description: str = ''
    strike_selection: StrikeSelection = StrikeSelection.ATM
    option_types: Tuple[str, ...] = ('P', 'C')
    leg_names: Tuple[str, ...] = ('put leg', 'call leg')
    sizes: Tuple[float, ...] = (-1.0, -1.0)
    deltas: Optional[Tuple[float, ...]] = (-0.25, 0.25)
    maturity_selection: RollMaturitySelection = RollMaturitySelection.WEEKLY_FRIDAY
    nearest_strike_on_grid: NearestStrikeOnGrid = NEAREST_STRIKE_ON_GRID
    lowest_take_profit_delta: Optional[float] = None  # the entire leg is unwind when any delta hits this level
    highest_take_profit_deltas: Optional[Tuple[Optional[float], ...]] = None

    def validate_exits(self) -> None:
        for name in ("lowest_take_profit_delta", "highest_take_profit_deltas"):
            if getattr(self, name, None) is not None:
                raise NotImplementedError(f"{name} is unsupported. Supply dated close instructions")

    @classmethod
    def rename(cls, obj: GenericOptionStrategy, name: str) -> GenericOptionStrategy:
        obj_dict = obj._asdict()
        obj_dict['name'] = name
        return cls(**obj_dict)


class BenchmarkOptionStrategy(GenericOptionStrategy, Enum):
    """
    Enlist base strategies
    """
    """
    #################### Straddles
    """
    ATM_STRADDLE_SHORT = GenericOptionStrategy(name='Short Straddle',
                                               strike_selection=StrikeSelection.ATM,
                                               option_types=('P', 'C'),
                                               sizes=(-1.0, -1.0),
                                               leg_names=('-ATM Put', '-ATM Call'),
                                               maturity_selection=MATURITY_SELECTION,
                                               nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                               description='Sell one ATM put and one ATM call on weekly Friday rolls.'
                                               )

    ATM_STRADDLE_LONG = GenericOptionStrategy(name='Long Straddle',
                                              strike_selection=StrikeSelection.ATM,
                                              option_types=('P', 'C'),
                                              sizes=(1.0, 1.0),
                                              leg_names=('+ATM Put', '+ATM Call'),
                                              maturity_selection=MATURITY_SELECTION,
                                              nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                              description='Buy one ATM put and one ATM call on weekly Friday rolls.'
                                              )
    """
    #################### Strangles
    """
    D25_STRANGLE_SHORT = GenericOptionStrategy(name='Short 25D Strangle',
                                               strike_selection=StrikeSelection.DELTA,
                                               option_types=('P', 'C'),
                                               sizes=(-1.0, -1.0),
                                               leg_names=('-D25 put', '-D25 call'),
                                               deltas=(-0.25, 0.25),
                                               maturity_selection=MATURITY_SELECTION,
                                               nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                               description=f"..."
                                               )

    D25_STRANGLE_LONG = GenericOptionStrategy(name='Long 25D Strangle',
                                              strike_selection=StrikeSelection.DELTA,
                                              option_types=('P', 'C'),
                                              sizes=(1.0, 1.0),
                                              leg_names=('D25 put', 'D25 call'),
                                              deltas=(-0.25, 0.25),
                                              maturity_selection=MATURITY_SELECTION,
                                              nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                              description=f"..."
                                              )

    D10_STRANGLE_LONG = GenericOptionStrategy(name='Long 10D Strangle',
                                              strike_selection=StrikeSelection.DELTA,
                                              option_types=('P', 'C'),
                                              sizes=(1.0, 1.0),
                                              leg_names=('10D put', '10D call'),
                                              deltas=(-0.1, 0.1),
                                              maturity_selection=MATURITY_SELECTION,
                                              nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                              description=f"..."
                                              )

    D10_STRANGLE_SHORT = GenericOptionStrategy(name='Short 10D Strangle',
                                               strike_selection=StrikeSelection.DELTA,
                                               option_types=('P', 'C'),
                                               sizes=(-1.0, -1.0),
                                               leg_names=('-D10 put', '-D10 call'),
                                               deltas=(-0.10, 0.10),
                                               maturity_selection=MATURITY_SELECTION,
                                               nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                               description=f"..."
                                               )

    """
    #################### Spreads
    """
    D25_CALL_SPREAD_LONG = GenericOptionStrategy(name='Long Call Spread',
                                                 strike_selection=StrikeSelection.DELTA,
                                                 option_types=('C', 'C'),
                                                 sizes=(-1.0, 2.0),
                                                 deltas=(0.5, 0.25),
                                                 leg_names=('-1*50D call', '+2*25D call'),
                                                 maturity_selection=MATURITY_SELECTION,
                                                 nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                 description='1x2 call ratio spread. Sell one 50-delta call and buy two 25-delta calls.'
                                                 )
    D25_CALL_SPREAD_SHORT = GenericOptionStrategy(name='Short Call spread',
                                                  strike_selection=StrikeSelection.DELTA,
                                                  option_types=('C', 'C'),
                                                  sizes=(1.0, -2.0),
                                                  deltas=(0.5, 0.25),
                                                  leg_names=('+1*50D call', '-2*25D call'),
                                                  maturity_selection=MATURITY_SELECTION,
                                                  nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                  description='1x2 call ratio spread. Buy one 50-delta call and sell two 25-delta calls.'
                                                  )

    D25_PUT_SPREAD_LONG = GenericOptionStrategy(name='Long Put Spread',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('P', 'P'),
                                                sizes=(-1.0, 2.0),
                                                deltas=(-0.5, -0.25),
                                                leg_names=('-1*50D put', '+2*25D put'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                description='1x2 put ratio spread. Sell one 50-delta put and buy two 25-delta puts.'
                                                )

    D25_PUT_SPREAD_SHORT = GenericOptionStrategy(name='Short Put Spread',
                                                 strike_selection=StrikeSelection.DELTA,
                                                 option_types=('P', 'P'),
                                                 sizes=(1.0, -2.0),
                                                 deltas=(-0.5, -0.25),
                                                 leg_names=('+1*50D put', '-2*25D put'),
                                                 maturity_selection=MATURITY_SELECTION,
                                                 nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                 description='1x2 put ratio spread. Buy one 50-delta put and sell two 25-delta puts.'
                                                 )


    """
    #################### Risk-reversals
    """
    D25_RR_SHORT = GenericOptionStrategy(name='Short 25D RR',
                                         strike_selection=StrikeSelection.DELTA,
                                         option_types=('P', 'C'),
                                         sizes=(1.0, -1.0),
                                         deltas=(-0.25, 0.25),
                                         leg_names=('+25D put', '-25D call'),
                                         maturity_selection=MATURITY_SELECTION,
                                         nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                         description='Buy one 25-delta put and sell one 25-delta call on weekly Friday rolls.'
                                         )

    D25_RR_LONG = GenericOptionStrategy(name='Long 25D RR',
                                        strike_selection=StrikeSelection.DELTA,
                                        option_types=('P', 'C'),
                                        sizes=(-1.0, 1.0),
                                        deltas=(-0.25, 0.25),
                                        leg_names=('-25D put', '+25D call'),
                                        maturity_selection=MATURITY_SELECTION,
                                        nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                        description='Sell one 25-delta put and buy one 25-delta call on weekly Friday rolls.'
                                        )
    """
    #################### Butterflies
    """
    D25_BUTTERFLY_SHORT = GenericOptionStrategy(name='Short 25D ButterFly',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('P', 'P', 'C', 'C'),
                                                sizes=(1.0, -1.0, -1.0, 1.0),
                                                deltas=(-0.25, -0.50, 0.50, 0.25),
                                                leg_names=('+OTM_PUT', '-ATM_PUT', '-ATM_CALL', '+OTM_CALL'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                description='Sell the 50-delta put and call and buy the 25-delta put and call.'
                                                )

    D25_BUTTERFLY_LONG = GenericOptionStrategy(name='Long 25D ButterFly',
                                               strike_selection=StrikeSelection.DELTA,
                                               option_types=('P', 'P', 'C', 'C'),
                                               sizes=(-1.0, 1.0, 1.0, -1.0),
                                               deltas=(-0.25, -0.50, 0.50, 0.25),
                                               leg_names=('-OTM_PUT', '+ATM_PUT', '+ATM_CALL', '-OTM_CALL'),
                                               maturity_selection=MATURITY_SELECTION,
                                               nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                               description='Buy the 50-delta put and call and sell the 25-delta put and call.'
                                               )

    D10_BUTTERFLY_SHORT = GenericOptionStrategy(name='Short 10D ButterFly',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('P', 'P', 'C', 'C'),
                                                sizes=(1.0, -1.0, -1.0, 1.0),
                                                deltas=(-0.10, -0.50, 0.50, 0.10),
                                                leg_names=('+OTM_PUT', '-ATM_PUT', '-ATM_CALL', '+OTM_CALL'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                description='Sell the 50-delta put and call and buy the 10-delta put and call.'
                                                )

    D10_BUTTERFLY_LONG = GenericOptionStrategy(name='Long D10 ButterFly',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('P', 'P', 'C', 'C'),
                                                sizes=(-1.0, 1.0, 1.0, -1.0),
                                                deltas=(-0.10, -0.50, 0.50, 0.10),
                                                leg_names=('-OTM_PUT', '+ATM_PUT', '+ATM_CALL', '-OTM_CALL'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                                description='Buy the 50-delta put and call and sell the 10-delta put and call.'
                                                )


    """
    #################### Bull/Bear Ratios
    """
    D30_BULL_RATIO_LONG = GenericOptionStrategy(name='Long Bull Ratio',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('C', 'C'),
                                                sizes=(-1.0, 2.0),
                                                deltas=(0.5, 0.3),
                                                leg_names=('-1*50D Call', '+2*30D Call'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)

    D30_BULL_RATIO_SHORT = GenericOptionStrategy(name='Short Bull Ratio',
                                                 strike_selection=StrikeSelection.DELTA,
                                                 option_types=('C', 'C'),
                                                 sizes=(1.0, -2.0),
                                                 deltas=(0.5, 0.3),
                                                 leg_names=('+1*50D Call', '-2*30D Call'),
                                                 maturity_selection=MATURITY_SELECTION,
                                                 nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)

    D30_BEAR_RATIO_LONG = GenericOptionStrategy(name='Long Bear Ratio',
                                                strike_selection=StrikeSelection.DELTA,
                                                option_types=('P', 'P'),
                                                sizes=(-1.0, 2.0),
                                                deltas=(-0.5, -0.3),
                                                leg_names=('-1*50D Put', '+2*30D Put'),
                                                maturity_selection=MATURITY_SELECTION,
                                                nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)

    D30_BEAR_RATIO_SHORT = GenericOptionStrategy(name='Short Bear Ratio',
                                                 strike_selection=StrikeSelection.DELTA,
                                                 option_types=('P', 'P'),
                                                 sizes=(1.0, -2.0),
                                                 deltas=(-0.5, -0.3),
                                                 leg_names=('+1*50D Put', '-2*30D Put'),
                                                 maturity_selection=MATURITY_SELECTION,
                                                 nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)

    """
    #################### Put Ratios
    """
    PUT_RATIO = GenericOptionStrategy(name='PutRatio',
                                      strike_selection=StrikeSelection.DELTA,
                                      option_types=('P', 'P'),
                                      sizes=(-1.0, 2.0),
                                      deltas=(-0.20, -0.10),
                                      lowest_take_profit_delta=None,
                                      leg_names=('-20D_PUT', '+2*10D_PUT'),
                                      maturity_selection=MATURITY_SELECTION,
                                      # Put delta decreases as strike increases, so ABOVE in
                                      # delta space preserves selection of the lower strike.
                                      nearest_strike_on_grid=NearestStrikeOnGrid.ABOVE,
                                      description=(
                                          "Sell one 20-delta put and buy two 10-delta puts at each Friday roll.")
                                      )

    """
    #################### Covered
    """
    COVERED_ATM_CALL = GenericOptionStrategy(name='Covered ATM Call',
                                             strike_selection=StrikeSelection.ATM, option_types=('C',), sizes=(-1.0,),
                                             leg_names=('-ATM_Call',),
                                             maturity_selection=MATURITY_SELECTION,
                                             nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                             description=(
                                                 "Hold one underlying unit against a short at-the-money call. Roll the call each Friday.")
                                             )

    PUT_PROTECTED = GenericOptionStrategy(name='Spot+35Delta Put',
                                          strike_selection=StrikeSelection.DELTA, option_types=('P',), sizes=(1.0,), deltas=(-0.35,),
                                          leg_names=('+35Delta_Put',),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                          description=(
                                              "Buy a put with a target delta of -0.35 against the underlying position each Friday.")
                                          )

    COVERED_D35_RR = GenericOptionStrategy(name='35Delta Collar',
                                           strike_selection=StrikeSelection.DELTA, option_types=('P', 'C'), sizes=(1.0, -1.0), deltas=(-0.35, 0.35),
                                           leg_names=('+35Delta_Put', '-35Delta_Call'),
                                           maturity_selection=MATURITY_SELECTION,
                                           nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID,
                                           description=(
                                               "For each underlying unit, buy a 35-delta put and sell a 35-delta call at each Friday roll.")
                                           )


class SingleLegStrategy(GenericOptionStrategy, Enum):
    """
    enumeration of option strategies
    """
    """
    #################### STRADDLE strategies
    """
    ATM_CALL_LONG = GenericOptionStrategy(name='Long ATM Call',
                                          strike_selection=StrikeSelection.ATM,
                                          option_types=('C', ),
                                          sizes=(1.0, ),
                                          leg_names=('+ATM Call', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D25_CALL_LONG = GenericOptionStrategy(name='Long 25D Call',
                                          strike_selection=StrikeSelection.DELTA,
                                          option_types=('C', ),
                                          sizes=(1.0, ),
                                          deltas=(0.25,),
                                          leg_names=('+25D Call', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D10_CALL_LONG = GenericOptionStrategy(name='Long 10D Call',
                                          strike_selection=StrikeSelection.DELTA,
                                          option_types=('C', ),
                                          sizes=(1.0, ),
                                          deltas=(0.10,),
                                          leg_names=('+10D Call', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    ATM_CALL_SHORT = GenericOptionStrategy(name='Short ATM Call',
                                           strike_selection=StrikeSelection.ATM,
                                           option_types=('C', ),
                                           sizes=(-1.0, ),
                                           leg_names=('-ATM Call', ),
                                           maturity_selection=MATURITY_SELECTION,
                                           nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D25_CALL_SHORT = GenericOptionStrategy(name='Short 25D Call',
                                           strike_selection=StrikeSelection.DELTA,
                                           option_types=('C', ),
                                           sizes=(-1.0, ),
                                           deltas=(0.25, ),
                                           leg_names=('-25D Call', ),
                                           maturity_selection=MATURITY_SELECTION,
                                           nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D10_CALL_SHORT = GenericOptionStrategy(name='Short 10D Call',
                                           strike_selection=StrikeSelection.DELTA,
                                           option_types=('C', ),
                                           sizes=(-1.0, ),
                                           deltas=(0.10, ),
                                           leg_names=('-10D Call', ),
                                           maturity_selection=MATURITY_SELECTION,
                                           nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    ATM_PUT_LONG = GenericOptionStrategy(name='Long ATM Put',
                                         strike_selection=StrikeSelection.ATM,
                                         option_types=('P', ),
                                         sizes=(1.0, ),
                                         leg_names=('+ATM Put', ),
                                         maturity_selection=MATURITY_SELECTION,
                                         nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D25_PUT_LONG = GenericOptionStrategy(name='Long 25D Put',
                                         strike_selection=StrikeSelection.DELTA,
                                         option_types=('P', ),
                                         sizes=(1.0, ),
                                         deltas=(-0.25, ),
                                         leg_names=('+25D Put', ),
                                         maturity_selection=MATURITY_SELECTION,
                                         nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D10_PUT_LONG = GenericOptionStrategy(name='Long 10D Put',
                                         strike_selection=StrikeSelection.DELTA,
                                         option_types=('P', ),
                                         sizes=(1.0, ),
                                         deltas=(-0.10, ),
                                         leg_names=('+10D Put', ),
                                         maturity_selection=MATURITY_SELECTION,
                                         nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    ATM_PUT_SHORT = GenericOptionStrategy(name='Short ATM Put',
                                          strike_selection=StrikeSelection.ATM,
                                          option_types=('P', ),
                                          sizes=(-1.0, ),
                                          leg_names=('+ATM Put', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D25_PUT_SHORT = GenericOptionStrategy(name='Short 25D Put',
                                          strike_selection=StrikeSelection.DELTA,
                                          option_types=('P', ),
                                          sizes=(-1.0, ),
                                          deltas=(-0.25,),
                                          leg_names=('-25D Put', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
    D10_PUT_SHORT = GenericOptionStrategy(name='Short 10D Put',
                                          strike_selection=StrikeSelection.DELTA,
                                          option_types=('P', ),
                                          sizes=(-1.0, ),
                                          deltas=(-0.10,),
                                          leg_names=('-10D Put', ),
                                          maturity_selection=MATURITY_SELECTION,
                                          nearest_strike_on_grid=NEAREST_STRIKE_ON_GRID)
